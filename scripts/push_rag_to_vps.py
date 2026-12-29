#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/push_rag_to_vps.py
==========================
Công cụ đồng bộ an toàn 4 bảng dữ liệu RAG từ máy cục bộ lên máy chủ VPS
(Local -> VPS), tuyệt đối không ghi đè hay làm mất 8 bảng dữ liệu nghiệp vụ
đang vận hành thực tế trên VPS (`danh_ba_can_bo`, `so_nhiem_vu`,
`lich_su_nhac_nho`, `so_tieu_chi`, `danh_muc_chuyen_de`, `xac_thuc_otp`,
`phien_dang_nhap`, `nhat_ky_hoi_thoai`).

Quy trình 5 bước an toàn (Human-in-the-Loop):
  1. Gộp WAL (PRAGMA wal_checkpoint) và đóng gói CHỈ 4 bảng RAG từ local vào tệp tạm.
  2. Hỏi xác nhận thủ công và mật khẩu SSH (không lưu mật khẩu dưới mọi hình thức).
  3. Dừng tạm dịch vụ `chuyenvienao`, tạo bản sao lưu DB đầy đủ trên VPS trước khi ghi.
  4. Thực thi giao dịch SQLite trên VPS: thay thế 4 bảng RAG + kiểm tra SHA-256
     toàn bộ các bảng ngoài RAG trước/sau khi ghi (tự động khôi phục nếu sai lệch).
  5. Khởi động lại dịch vụ `chuyenvienao` và kiểm tra `/health`.

Chạy:
    python scripts/push_rag_to_vps.py
    python scripts/push_rag_to_vps.py --dry-run
"""

import argparse
import getpass
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL_DB_PATH = BASE_DIR / "data" / "chuyen_vien_ao.db"

VPS_IP = "45.119.82.227"
VPS_PORT = 22
VPS_USER = "root"
REMOTE_APP_DIR = "/opt/chuyenvienao"
REMOTE_DB_PATH = f"{REMOTE_APP_DIR}/data/chuyen_vien_ao.db"
REMOTE_BACKUP_DIR = f"{REMOTE_APP_DIR}/backups"
REMOTE_PYTHON = f"{REMOTE_APP_DIR}/.venv/bin/python"

RAG_COPY_TABLES = ("so_van_ban", "van_ban_lien_ket", "van_ban_chunks", "van_ban_vectors")

# Phân vùng A — Dữ liệu vận hành & Trí nhớ sống (VPS là Master, kéo 1 chiều VPS -> Local bằng --pull-ops)
OPS_PULL_TABLES = (
    "danh_ba_can_bo",
    "can_bo_context",
    "so_nhiem_vu",
    "lich_su_nhac_nho",
    "nhat_ky_hoi_thoai",
    "phien_hoi_thoai_state",
    "phien_dang_nhap",
    "agent_memory_facts",
    "agent_episodes",
    "agent_telemetry_events",
    "agent_learning_proposals",
    "collection_campaigns",
    "collection_targets",
    "outbound_message_queue",
)

# Các bảng bảo vệ tuyệt đối khi chạy --pull-ops (thuộc Phân vùng B RAG & quét ĐHTN cục bộ)
LOCAL_PROTECTED_ON_PULL = (
    "so_van_ban",
    "van_ban_lien_ket",
    "van_ban_chunks",
    "van_ban_vectors",
    "dhtn_sync_state",
    "dhtn_vb_di_processed",
)


def _import_paramiko():
    """Tải paramiko khi cần kết nối SSH/SFTP."""
    try:
        import paramiko
        return paramiko
    except ImportError:
        print("Đang cài đặt thư viện paramiko...")
        os.system(f'"{sys.executable}" -m pip install paramiko')
        import paramiko
        return paramiko


def parse_args() -> argparse.Namespace:
    """Phân tích tham số dòng lệnh."""
    parser = argparse.ArgumentParser(
        description="Đồng bộ an toàn 4 bảng dữ liệu RAG từ máy cục bộ lên VPS."
    )
    parser.add_argument("--host", default=VPS_IP, help="Địa chỉ IP/Hostname VPS")
    parser.add_argument("--port", type=int, default=VPS_PORT, help="Cổng SSH")
    parser.add_argument("--user", default=VPS_USER, help="Tài khoản SSH")
    parser.add_argument(
        "--ssh-key",
        default=None,
        help="Đường dẫn khoá bí mật SSH (mặc định tự dò ~/.ssh/id_ed25519_vps, id_ed25519, id_rsa; rơi về mật khẩu nếu không có).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chỉ kiểm tra và đóng gói dữ liệu RAG ở máy cục bộ, không tải lên VPS.",
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Cho phép đồng bộ ngay cả khi kho RAG cục bộ đang có 0 văn bản.",
    )
    parser.add_argument(
        "--sync-tasks",
        action="store_true",
        help="Gộp thêm (upsert không xoá) các nhiệm vụ mới từ bảng so_nhiem_vu cục bộ lên VPS.",
    )
    parser.add_argument(
        "--sync-memory",
        action="store_true",
        help="Gộp thêm sự thật tổ chức (agent_memory_facts scope='ORG') và kinh nghiệm thực chiến (agent_episodes ACTIVE) lên VPS (tuyệt đối không chạm ký ức cá nhân CADRE).",
    )
    parser.add_argument(
        "--memory-only",
        action="store_true",
        help="Chỉ đồng bộ nhanh Trí nhớ Tổ chức (ORG facts + Episodes) lên VPS, giữ nguyên không tải lại 4 bảng RAG.",
    )
    parser.add_argument(
        "--pull-ops",
        action="store_true",
        help="Kéo 1 chiều Phân vùng A (dữ liệu vận hành, danh bạ Zalo, sổ nhiệm vụ, nhật ký chat, trí nhớ & chiến dịch 6 cơ quan) từ VPS về máy cục bộ; bảo toàn tuyệt đối 4 bảng RAG & ĐHTN cục bộ.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Bỏ qua bước hỏi xác nhận y/N (vẫn yêu cầu nhập mật khẩu SSH).",
    )
    return parser.parse_args()


def sha256_file(path: Path) -> str:
    """Tính mã băm SHA-256 của một tệp nhị phân."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_local_rag(db_path: Path) -> Dict[str, int]:
    """Đọc số lượng bản ghi hiện có trong 4 bảng RAG ở máy cục bộ."""
    if not db_path.exists():
        raise FileNotFoundError(f"Không tìm thấy CSDL cục bộ tại: {db_path}")

    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        counts = {
            "so_van_ban": conn.execute("SELECT COUNT(*) FROM so_van_ban").fetchone()[0],
            "van_ban_chunks": conn.execute("SELECT COUNT(*) FROM van_ban_chunks").fetchone()[0],
            "van_ban_vectors": conn.execute("SELECT COUNT(*) FROM van_ban_vectors").fetchone()[0],
            "van_ban_fts": conn.execute("SELECT COUNT(*) FROM van_ban_fts").fetchone()[0],
            "van_ban_fts_nodiacritic": conn.execute("SELECT COUNT(*) FROM van_ban_fts_nodiacritic").fetchone()[0],
            "van_ban_lien_ket": conn.execute("SELECT COUNT(*) FROM van_ban_lien_ket").fetchone()[0],
            "with_embedding": conn.execute(
                "SELECT COUNT(*) FROM van_ban_chunks WHERE embedding IS NOT NULL"
            ).fetchone()[0],
        }
        # Đếm bổ sung Trí nhớ Tổ chức (ORG facts & ACTIVE episodes) nếu bảng đã tồn tại
        has_facts = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_memory_facts'").fetchone())
        has_eps = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_episodes'").fetchone())
        counts["org_facts"] = (
            conn.execute(
                "SELECT COUNT(*) FROM agent_memory_facts WHERE scope='ORG' AND status IN ('ACTIVE', 'SUPERSEDED')"
            ).fetchone()[0]
            if has_facts else 0
        )
        counts["active_episodes"] = (
            conn.execute(
                "SELECT COUNT(*) FROM agent_episodes WHERE status='ACTIVE'"
            ).fetchone()[0]
            if has_eps else 0
        )
        return counts
    finally:
        conn.close()


def _copy_table_to_staging(src: sqlite3.Connection, dst: sqlite3.Connection, table_name: str, src_query: Optional[str] = None) -> int:
    """Sao chép toàn bộ cột và dữ liệu của một bảng sang CSDL tạm."""
    rows = src.execute(src_query or f"SELECT * FROM {table_name}").fetchall()
    col_info = src.execute(f"PRAGMA table_info({table_name})").fetchall() if not src_query else None

    if src_query:
        desc = src.execute(src_query).description
        cols = [d[0] for d in desc]
        col_defs = ", ".join(f'"{c}"' for c in cols)
        dst.execute(f'CREATE TABLE "{table_name}" ({col_defs});')
    else:
        cols = [r[1] for r in col_info]
        # Tạo bảng staging có cùng danh sách cột để giữ nguyên kiểu dữ liệu
        schema_sql = src.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
        ).fetchone()[0]
        dst.execute(schema_sql)

    if rows:
        placeholders = ", ".join(["?"] * len(cols))
        quoted_cols = ", ".join(f'"{c}"' for c in cols)
        dst.executemany(
            f'INSERT INTO "{table_name}" ({quoted_cols}) VALUES ({placeholders});',
            [tuple(r) for r in rows],
        )
    return len(rows)


def build_rag_staging_db(
    local_db: Path,
    staging_db: Path,
    include_tasks: bool = False,
    include_memory: bool = False,
    skip_rag: bool = False,
) -> Tuple[Dict[str, int], str]:
    """
    Trích xuất CHỈ 4 bảng RAG từ CSDL cục bộ sang một tệp SQLite tạm độc lập.
    - Nếu include_tasks=True, đóng gói thêm bảng `so_nhiem_vu` để gộp an toàn (không xoá dữ liệu VPS).
    - Nếu include_memory=True, đóng gói thêm sự thật tổ chức (`scope='ORG'`) và `agent_episodes` (`ACTIVE`),
      tuyệt đối KHÔNG lấy ký ức cá nhân (`scope='CADRE'`).
    - Nếu skip_rag=True (`--memory-only`), bỏ qua 4 bảng RAG để chỉ đồng bộ nhanh trí nhớ.
    """
    if staging_db.exists():
        staging_db.unlink()

    src = sqlite3.connect(str(local_db), timeout=30.0)
    dst = sqlite3.connect(str(staging_db), timeout=30.0)
    try:
        src.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        counts: Dict[str, int] = {}
        with dst:
            if not skip_rag:
                for tbl in RAG_COPY_TABLES:
                    counts[tbl] = _copy_table_to_staging(src, dst, tbl)
                counts["van_ban_fts"] = _copy_table_to_staging(
                    src,
                    dst,
                    "van_ban_fts_rows",
                    src_query=(
                        "SELECT chunk_id, doc_id, so_hieu_vb, trich_yeu, section_path, chunk_text "
                        "FROM van_ban_fts"
                    ),
                )
                counts["van_ban_fts_nodiacritic"] = _copy_table_to_staging(
                    src,
                    dst,
                    "van_ban_fts_nodiacritic_rows",
                    src_query=(
                        "SELECT chunk_id, doc_id, so_hieu_vb, trich_yeu_nodiacritic, section_path_nodiacritic, search_text_nodiacritic "
                        "FROM van_ban_fts_nodiacritic"
                    ),
                )
            if include_tasks:
                counts["so_nhiem_vu"] = _copy_table_to_staging(src, dst, "so_nhiem_vu")
            if include_memory:
                has_facts = bool(src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_memory_facts'").fetchone())
                has_eps = bool(src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_episodes'").fetchone())
                if has_facts:
                    counts["staging_org_facts"] = _copy_table_to_staging(
                        src,
                        dst,
                        "staging_org_facts",
                        src_query=(
                            "SELECT scope, subject, predicate, object_value, valid_from, valid_to, "
                            "status, source_type, source_ref, pinned, confidence, approved_by "
                            "FROM agent_memory_facts "
                            "WHERE scope = 'ORG' AND status IN ('ACTIVE', 'SUPERSEDED') "
                            "ORDER BY fact_id ASC"
                        ),
                    )
                else:
                    counts["staging_org_facts"] = 0
                if has_eps:
                    counts["staging_episodes"] = _copy_table_to_staging(
                        src,
                        dst,
                        "staging_episodes",
                        src_query=(
                            "SELECT category, doc_type, context_summary, action_taken, lesson_learned, "
                            "tags, source_ref, embedding, embedding_dim, embedding_model, hit_count, pinned, status, approved_by "
                            "FROM agent_episodes "
                            "WHERE status = 'ACTIVE' "
                            "ORDER BY episode_id ASC"
                        ),
                    )
                else:
                    counts["staging_episodes"] = 0
    finally:
        src.close()
        dst.close()

    return counts, sha256_file(staging_db)


def build_remote_merge_script() -> str:
    """
    Sinh đoạn mã Python thực thi trên VPS để hoán đổi nguyên tử CHỈ 4 bảng RAG
    và/hoặc gộp an toàn Trí nhớ Tổ chức (ORG facts + ACTIVE episodes),
    kèm kiểm tra SHA-256 toàn bộ dữ liệu ngoài phạm vi (đặc biệt bảo toàn CADRE facts).
    """
    return r'''
import hashlib, json, shutil, sqlite3, sys, unicodedata
from datetime import date, timedelta

remote_db = sys.argv[1]
staging_db = sys.argv[2]
expected_sha = sys.argv[3]
backup_db = sys.argv[4]

def strip_accents(text):
    if not text:
        return ""
    s = str(text).replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower().strip()

def prev_day_iso(iso_str):
    try:
        if iso_str and len(iso_str) >= 10:
            return (date.fromisoformat(iso_str[:10]) - timedelta(days=1)).isoformat()
    except Exception:
        pass
    return date.today().isoformat()

def calc_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

actual_sha = calc_sha(staging_db)
if actual_sha != expected_sha:
    raise RuntimeError(f"Checksum tệp staging không khớp: {actual_sha} != {expected_sha}")

def get_non_target_tables(conn, has_rag=True, has_tasks=False, has_memory=False):
    excluded = {"sqlite_sequence"}
    if has_rag:
        excluded.update({
            "so_van_ban", "van_ban_chunks", "van_ban_vectors", "van_ban_lien_ket",
            "van_ban_fts", "van_ban_fts_nodiacritic",
        })
    if has_tasks:
        excluded.add("so_nhiem_vu")
    if has_memory:
        excluded.update({"agent_memory_facts", "agent_episodes", "agent_episodes_fts"})
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    out = []
    for r in rows:
        name = r[0]
        if name in excluded:
            continue
        if has_rag and name.startswith("van_ban_fts_"):
            continue
        if has_memory and name.startswith("agent_episodes_fts_"):
            continue
        out.append(name)
    return out

def snapshot_tables(conn, tables):
    snap = {}
    for tbl in tables:
        data = conn.execute(f'SELECT * FROM "{tbl}"').fetchall()
        payload = json.dumps([list(r) for r in data], ensure_ascii=False, default=str)
        snap[tbl] = (len(data), hashlib.sha256(payload.encode("utf-8")).hexdigest())
    return snap

def snapshot_cadre_facts(conn):
    has_tbl = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_memory_facts'").fetchone())
    if not has_tbl:
        return (0, "missing")
    rows = conn.execute(
        "SELECT * FROM agent_memory_facts WHERE scope = 'CADRE' ORDER BY fact_id ASC"
    ).fetchall()
    payload = json.dumps([list(r) for r in rows], ensure_ascii=False, default=str)
    return (len(rows), hashlib.sha256(payload.encode("utf-8")).hexdigest())

conn = sqlite3.connect(remote_db, timeout=30.0)
try:
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
finally:
    conn.close()

shutil.copy2(remote_db, backup_db)

conn = sqlite3.connect(remote_db, timeout=30.0)
try:
    conn.execute("PRAGMA foreign_keys=ON;")
    _probe = sqlite3.connect(staging_db, timeout=15.0)
    staging_tables = {
        r[0] for r in _probe.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    _probe.close()

    has_staging_rag = "so_van_ban" in staging_tables
    has_staging_tasks = "so_nhiem_vu" in staging_tables
    has_staging_facts = "staging_org_facts" in staging_tables
    has_staging_episodes = "staging_episodes" in staging_tables
    has_staging_memory = has_staging_facts or has_staging_episodes

    non_target = get_non_target_tables(
        conn, has_rag=has_staging_rag, has_tasks=has_staging_tasks, has_memory=has_staging_memory
    )
    pre_snap = snapshot_tables(conn, non_target)
    pre_cadre_snap = snapshot_cadre_facts(conn) if has_staging_memory else None

    if has_staging_rag:
        # Đảm bảo bảng van_ban_vectors và van_ban_fts_nodiacritic tồn tại trên VPS
        conn.execute("""
        CREATE TABLE IF NOT EXISTS van_ban_vectors (
            vec_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chunk_id INTEGER NOT NULL,
            doc_id TEXT NOT NULL,
            section_label TEXT,
            sub_index INTEGER DEFAULT 0,
            embedding BLOB NOT NULL,
            embedding_dim INTEGER DEFAULT 3072,
            embedding_model TEXT DEFAULT 'gemini-embedding-001',
            FOREIGN KEY (chunk_id) REFERENCES van_ban_chunks(chunk_id) ON DELETE CASCADE
        );
        """)
        conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS van_ban_fts_nodiacritic USING fts5(
            chunk_id UNINDEXED,
            doc_id UNINDEXED,
            so_hieu_vb,
            trich_yeu_nodiacritic,
            section_path_nodiacritic,
            search_text_nodiacritic,
            tokenize="unicode61 remove_diacritics 2 tokenchars '-/.'"
        );
        """)

    # Kiểm tra cấu trúc bảng nguồn trong staging
    conn.execute("ATTACH DATABASE ? AS src;", (staging_db,))

    def table_cols(db_prefix, tbl):
        return [r[1] for r in conn.execute(f'PRAGMA {db_prefix}.table_info("{tbl}")').fetchall()]

    merged_facts = 0
    superseded_facts = 0
    merged_episodes = 0

    with conn:
        if has_staging_rag:
            copy_tables = ("so_van_ban", "van_ban_lien_ket", "van_ban_chunks", "van_ban_vectors")
            col_map = {}
            for tbl in copy_tables:
                dst_cols = table_cols("main", tbl)
                src_cols = set(table_cols("src", tbl))
                shared = [c for c in dst_cols if c in src_cols]
                if not shared:
                    raise RuntimeError(f"Bảng {tbl} không có cột tương thích giữa local và VPS!")
                col_map[tbl] = shared

            conn.execute("DELETE FROM main.van_ban_fts_nodiacritic;")
            conn.execute("DELETE FROM main.van_ban_fts;")
            conn.execute("DELETE FROM main.van_ban_vectors;")
            conn.execute("DELETE FROM main.van_ban_chunks;")
            conn.execute("DELETE FROM main.van_ban_lien_ket;")
            conn.execute("DELETE FROM main.so_van_ban;")

            for tbl in copy_tables:
                cols_sql = ", ".join(f'"{c}"' for c in col_map[tbl])
                conn.execute(f'INSERT INTO main."{tbl}" ({cols_sql}) SELECT {cols_sql} FROM src."{tbl}";')

            conn.execute(
                """
                INSERT INTO main.van_ban_fts (
                    chunk_id, doc_id, so_hieu_vb, trich_yeu, section_path, chunk_text
                )
                SELECT chunk_id, doc_id, so_hieu_vb, trich_yeu, section_path, chunk_text
                FROM src.van_ban_fts_rows;
                """
            )
            conn.execute(
                """
                INSERT INTO main.van_ban_fts_nodiacritic (
                    chunk_id, doc_id, so_hieu_vb, trich_yeu_nodiacritic, section_path_nodiacritic, search_text_nodiacritic
                )
                SELECT chunk_id, doc_id, so_hieu_vb, trich_yeu_nodiacritic, section_path_nodiacritic, search_text_nodiacritic
                FROM src.van_ban_fts_nodiacritic_rows;
                """
            )

        # Gộp thêm nhiệm vụ mới từ local (chỉ chèn bản ghi chưa tồn tại theo task_fingerprint & task_id, không xoá dữ liệu VPS)
        if has_staging_tasks:
            dst_tcols = table_cols("main", "so_nhiem_vu")
            src_tcols = set(table_cols("src", "so_nhiem_vu"))
            shared_tcols = [c for c in dst_tcols if c in src_tcols]
            if shared_tcols:
                tcols_sql = ", ".join(f'"{c}"' for c in shared_tcols)
                conn.execute(
                    f"""
                    INSERT OR IGNORE INTO main.so_nhiem_vu ({tcols_sql})
                    SELECT {tcols_sql} FROM src.so_nhiem_vu
                    WHERE task_fingerprint NOT IN (SELECT task_fingerprint FROM main.so_nhiem_vu WHERE task_fingerprint IS NOT NULL)
                      AND task_id NOT IN (SELECT task_id FROM main.so_nhiem_vu);
                    """
                )

        # Gộp an toàn sự thật tổ chức ORG (tuyệt đối KHÔNG đụng CADRE)
        if has_staging_facts:
            src_facts = conn.execute(
                """
                SELECT scope, subject, predicate, object_value, valid_from, valid_to,
                       status, source_type, source_ref, pinned, confidence, approved_by
                FROM src.staging_org_facts
                WHERE scope = 'ORG' AND status IN ('ACTIVE', 'SUPERSEDED')
                """
            ).fetchall()
            for r in src_facts:
                scope, subject, predicate, object_value, valid_from, valid_to, st, source_type, source_ref, pinned, confidence, approved_by = r
                exists = conn.execute(
                    """
                    SELECT 1 FROM main.agent_memory_facts
                    WHERE scope = 'ORG' AND subject = ? AND predicate = ? AND object_value = ?
                      AND COALESCE(valid_from, '') = COALESCE(?, '')
                    LIMIT 1;
                    """,
                    (subject, predicate, object_value, valid_from),
                ).fetchone()
                if exists:
                    continue
                old_active_ids = []
                if st == "ACTIVE":
                    old_rows = conn.execute(
                        """
                        SELECT fact_id FROM main.agent_memory_facts
                        WHERE scope = 'ORG' AND subject = ? AND predicate = ? AND status = 'ACTIVE'
                          AND object_value != ?;
                        """,
                        (subject, predicate, object_value),
                    ).fetchall()
                    old_active_ids = [int(x[0]) for x in old_rows]
                cur_ins = conn.execute(
                    """
                    INSERT INTO main.agent_memory_facts (
                        scope, owner_can_bo_id, subject, predicate, object_value,
                        valid_from, valid_to, status, source_type, source_ref,
                        pinned, confidence, approved_by, created_at, updated_at
                    ) VALUES ('ORG', NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP);
                    """,
                    (subject, predicate, object_value, valid_from, valid_to, st, source_type, source_ref, pinned, confidence, approved_by),
                )
                new_fact_id = int(cur_ins.lastrowid)
                merged_facts += 1
                if old_active_ids:
                    new_valid_to = prev_day_iso(valid_from)
                    for old_id in old_active_ids:
                        conn.execute(
                            """
                            UPDATE main.agent_memory_facts
                            SET status = 'SUPERSEDED',
                                valid_to = ?,
                                superseded_by = ?,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE fact_id = ?;
                            """,
                            (new_valid_to, new_fact_id, old_id),
                        )
                        superseded_facts += 1

        # Gộp an toàn ca kinh nghiệm thực chiến ACTIVE + đồng bộ FTS5
        if has_staging_episodes:
            has_ep_fts = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_episodes_fts'").fetchone())
            src_eps = conn.execute(
                """
                SELECT category, doc_type, context_summary, action_taken, lesson_learned,
                       tags, source_ref, embedding, embedding_dim, embedding_model, hit_count, pinned, status, approved_by
                FROM src.staging_episodes
                WHERE status = 'ACTIVE'
                """
            ).fetchall()
            for r in src_eps:
                category, doc_type, ctx_sum, act, lesson, tags, source_ref, emb, emb_dim, emb_model, hit_cnt, pinned, st, approved_by = r
                exists = conn.execute(
                    """
                    SELECT 1 FROM main.agent_episodes
                    WHERE category = ? AND doc_type = ? AND context_summary = ? AND lesson_learned = ?
                    LIMIT 1;
                    """,
                    (category, doc_type, ctx_sum, lesson),
                ).fetchone()
                if exists:
                    continue
                cur_ep = conn.execute(
                    """
                    INSERT INTO main.agent_episodes (
                        category, doc_type, context_summary, action_taken, lesson_learned,
                        tags, source_ref, embedding, embedding_dim, embedding_model,
                        hit_count, pinned, status, approved_by, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, CURRENT_TIMESTAMP);
                    """,
                    (category, doc_type, ctx_sum, act, lesson, tags, source_ref, emb, emb_dim or 0, emb_model or "", hit_cnt, pinned, approved_by),
                )
                new_ep_id = int(cur_ep.lastrowid)
                if has_ep_fts:
                    nodia = strip_accents(f"{category} {doc_type} {ctx_sum} {act} {lesson} {tags}")
                    conn.execute(
                        """
                        INSERT INTO main.agent_episodes_fts (
                            episode_id, category, doc_type, context_summary, action_taken, lesson_learned, tags, search_nodiacritic
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (new_ep_id, category, doc_type, ctx_sum, act, lesson, tags or "", nodia),
                    )
                merged_episodes += 1

    conn.execute("DETACH DATABASE src;")

    post_snap = snapshot_tables(conn, non_target)
    if pre_snap != post_snap:
        raise RuntimeError(f"CẢNH BÁO: Dữ liệu ngoài phạm vi bị biến đổi! Đã chặn lại. pre={pre_snap} post={post_snap}")

    if has_staging_memory:
        post_cadre_snap = snapshot_cadre_facts(conn)
        if pre_cadre_snap != post_cadre_snap:
            raise RuntimeError(f"CẢNH BÁO: Ký ức cá nhân CADRE bị biến đổi! Đã chặn lại. pre={pre_cadre_snap} post={post_cadre_snap}")

    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    counts = {
        "so_van_ban": conn.execute("SELECT COUNT(*) FROM so_van_ban").fetchone()[0],
        "van_ban_chunks": conn.execute("SELECT COUNT(*) FROM van_ban_chunks").fetchone()[0],
        "van_ban_vectors": conn.execute("SELECT COUNT(*) FROM van_ban_vectors").fetchone()[0],
        "van_ban_fts": conn.execute("SELECT COUNT(*) FROM van_ban_fts").fetchone()[0],
        "van_ban_fts_nodiacritic": conn.execute("SELECT COUNT(*) FROM van_ban_fts_nodiacritic").fetchone()[0],
        "van_ban_lien_ket": conn.execute("SELECT COUNT(*) FROM van_ban_lien_ket").fetchone()[0],
    }
    print(json.dumps({
        "rag_counts": counts,
        "memory_merged": {
            "org_facts_added": merged_facts,
            "org_facts_superseded": superseded_facts,
            "episodes_added": merged_episodes,
            "cadre_facts_preserved": pre_cadre_snap[0] if pre_cadre_snap else None,
        },
        "non_target_preserved": {k: v[0] for k, v in post_snap.items()},
    }, ensure_ascii=False))
except Exception:
    conn.close()
    shutil.copy2(backup_db, remote_db)
    raise
finally:
    try:
        conn.close()
    except Exception:
        pass
'''


def exec_remote_checked(ssh, command: str, stdin_payload: Optional[str] = None) -> str:
    """Thực thi lệnh SSH và ném lỗi nếu exit code khác 0."""
    stdin, stdout, stderr = ssh.exec_command(command)
    if stdin_payload is not None:
        stdin.write(stdin_payload)
        stdin.flush()
        stdin.channel.shutdown_write()

    out = stdout.read().decode("utf-8", errors="replace").strip()
    err = stderr.read().decode("utf-8", errors="replace").strip()
    exit_code = stdout.channel.recv_exit_status()
    if exit_code != 0:
        raise RuntimeError(f"Lệnh VPS thất bại (exit={exit_code}): {command}\nSTDERR: {err}\nSTDOUT: {out}")
    return out


def _hash_tables_snapshot(conn: sqlite3.Connection, table_names: Tuple[str, ...]) -> Dict[str, str]:
    """Tính mã băm SHA-256 kiểm chứng toàn vẹn dữ liệu cho danh sách bảng được bảo vệ."""
    existing = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    hashes: Dict[str, str] = {}
    for tbl in table_names:
        if tbl not in existing:
            hashes[tbl] = "ABSENT"
            continue
        h = hashlib.sha256()
        for row in conn.execute(f'SELECT * FROM "{tbl}" ORDER BY rowid ASC'):
            h.update(repr(row).encode("utf-8"))
        hashes[tbl] = h.hexdigest()
    return hashes


def merge_ops_snapshot_into_local(
    local_db_path: Path,
    ops_db_path: Path,
    backup_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Gộp an toàn các bảng Phân vùng A (`OPS_PULL_TABLES`) từ bản Operational snapshot của VPS
    vào CSDL cục bộ. Kiểm chứng SHA-256 trước/sau cho toàn bộ các bảng Phân vùng B RAG & ĐHTN cục bộ;
    nếu sai lệch dù chỉ 1 byte sẽ tự động ROLLBACK và khôi phục bản sao lưu.
    """
    if not local_db_path.exists():
        raise FileNotFoundError(f"Không tìm thấy CSDL cục bộ: {local_db_path}")
    if not ops_db_path.exists():
        raise FileNotFoundError(f"Không tìm thấy gói Operational snapshot: {ops_db_path}")

    if backup_path is not None:
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        src_b = sqlite3.connect(str(local_db_path), timeout=30.0)
        dst_b = sqlite3.connect(str(backup_path))
        try:
            src_b.backup(dst_b, pages=200)
        finally:
            dst_b.close()
            src_b.close()

    local_conn = sqlite3.connect(str(local_db_path), timeout=30.0)
    ops_conn = sqlite3.connect(f"file:{ops_db_path}?mode=ro", uri=True)
    updated_counts: Dict[str, int] = {}

    try:
        before_hashes = _hash_tables_snapshot(local_conn, LOCAL_PROTECTED_ON_PULL)
        local_tables = {
            r[0]
            for r in local_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        ops_tables = {
            r[0]
            for r in ops_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }

        local_conn.execute("PRAGMA foreign_keys = OFF;")
        local_conn.execute("BEGIN IMMEDIATE;")

        for tbl in OPS_PULL_TABLES:
            if tbl not in local_tables or tbl not in ops_tables:
                continue
            local_cols = [r[1] for r in local_conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
            ops_cols = [r[1] for r in ops_conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
            common_cols = [c for c in local_cols if c in ops_cols]
            if not common_cols:
                continue

            cols_sql = ", ".join(f'"{c}"' for c in common_cols)
            placeholders = ", ".join("?" for _ in common_cols)
            rows = ops_conn.execute(f'SELECT {cols_sql} FROM "{tbl}"').fetchall()

            local_conn.execute(f'DELETE FROM "{tbl}";')
            if rows:
                local_conn.executemany(
                    f'INSERT INTO "{tbl}" ({cols_sql}) VALUES ({placeholders});',
                    rows,
                )
            updated_counts[tbl] = len(rows)

        # Đồng bộ lại chỉ mục FTS5 cho agent_episodes nếu có
        if "agent_episodes_fts" in local_tables and "agent_episodes" in local_tables:
            local_conn.execute("DELETE FROM agent_episodes_fts;")
            ep_rows = local_conn.execute(
                "SELECT episode_id, category, doc_type, context_summary, action_taken, lesson_learned, tags "
                "FROM agent_episodes WHERE status = 'ACTIVE';"
            ).fetchall()
            if ep_rows:
                import unicodedata
                def _no_acc(s: str) -> str:
                    s = str(s or "").replace("đ", "d").replace("Đ", "D")
                    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
                fts_cols = [r[1] for r in local_conn.execute("PRAGMA table_info(agent_episodes_fts)").fetchall()]
                if "content_nodiacritic" in fts_cols:
                    for r in ep_rows:
                        joined = f"{r[3] or ''} {r[4] or ''} {r[5] or ''} {r[6] or ''}"
                        local_conn.execute(
                            "INSERT INTO agent_episodes_fts (episode_id, category, doc_type, content, content_nodiacritic) VALUES (?, ?, ?, ?, ?);",
                            (r[0], r[1], r[2], joined, _no_acc(joined)),
                        )

        after_hashes = _hash_tables_snapshot(local_conn, LOCAL_PROTECTED_ON_PULL)
        if before_hashes != after_hashes:
            local_conn.execute("ROLLBACK;")
            raise RuntimeError("Phát hiện sai lệch SHA-256 ở bảng RAG/ĐHTN cục bộ -> đã tự động ROLLBACK!")

        local_conn.commit()
        local_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        return {
            "ok": True,
            "updated_tables": updated_counts,
            "protected_verified": True,
            "backup_path": str(backup_path) if backup_path else None,
        }
    except Exception:
        try:
            local_conn.rollback()
        except Exception:
            pass
        raise
    finally:
        ops_conn.close()
        local_conn.close()


def _read_ssh_password(user: str, host: str) -> str:
    """Đọc mật khẩu SSH an toàn (getpass khi tương tác, stdin khi chạy pipeline — không lưu mật khẩu)."""
    if sys.stdin.isatty():
        return getpass.getpass(f"🔑 Nhập mật khẩu SSH cho {user}@{host}: ")
    return sys.stdin.readline().strip()


def _discover_ssh_key_paths(explicit_key: Optional[str] = None) -> List[Path]:
    """Trả về danh sách khoá SSH hiện có trên máy (ưu tiên khoá chỉ định, sau đó ~/.ssh/id_ed25519_vps, id_ed25519, id_rsa)."""
    candidates: List[Path] = []
    if explicit_key:
        candidates.append(Path(explicit_key).expanduser())
    ssh_dir = Path.home() / ".ssh"
    for name in ("id_ed25519_vps", "id_ed25519", "id_rsa"):
        p = ssh_dir / name
        if p not in candidates:
            candidates.append(p)
    return [p for p in candidates if p.is_file()]


def _connect_ssh_client(args: argparse.Namespace):
    """
    Kết nối SSH tới VPS:
      1. Ưu tiên xác thực bằng SSH key (không đụng mật khẩu).
      2. Nếu không có SSH key hợp lệ, rơi về hỏi mật khẩu ẩn qua getpass/stdin.
    """
    paramiko = _import_paramiko()
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    key_paths = _discover_ssh_key_paths(getattr(args, "ssh_key", None))
    for key_path in key_paths:
        try:
            ssh.connect(
                hostname=args.host,
                port=args.port,
                username=args.user,
                key_filename=str(key_path),
                timeout=15,
                banner_timeout=15,
                allow_agent=False,
                look_for_keys=False,
            )
            print(f"  ✓ Xác thực SSH bằng khoá riêng thành công: {key_path.name}")
            return ssh
        except Exception:
            try:
                ssh.close()
            except Exception:
                pass

    password = _read_ssh_password(args.user, args.host)
    if not password:
        print("❌ Không tìm thấy SSH key hợp lệ và chưa nhập mật khẩu SSH. Huỷ tác vụ.")
        sys.exit(1)

    ssh.connect(
        hostname=args.host,
        port=args.port,
        username=args.user,
        password=password,
        timeout=15,
        banner_timeout=15,
        allow_agent=False,
        look_for_keys=False,
    )
    return ssh


def pull_ops_from_vps(args: argparse.Namespace) -> None:
    """Kéo 1 chiều toàn bộ Phân vùng A (dữ liệu vận hành & trí nhớ sống) từ VPS về máy cục bộ."""
    print("=" * 76)
    print("   📥 KÉO AN TOÀN PHÂN VÙNG A TỪ VPS VỀ MÁY CỤC BỘ (VPS -> LOCAL)          ")
    print("=" * 76)
    print(f"🔹 Nguồn (VPS Master): {args.user}@{args.host}:{REMOTE_DB_PATH}")
    print(f"🔹 Đích (Local DB):    {LOCAL_DB_PATH}")
    print(f"🔹 Phạm vi kéo ({len(OPS_PULL_TABLES)} bảng): Danh bạ Zalo, Sổ nhiệm vụ, Chat log, Trí nhớ, Harness 6 cơ quan")
    print("🔹 Bảo toàn tuyệt đối (SHA-256): 4 bảng RAG + 2 bảng đồng bộ ĐHTN cục bộ")
    print("=" * 76)

    if not args.yes:
        confirm = input("\n⚠️  Xác nhận kéo dữ liệu vận hành & trí nhớ từ VPS về Local DB? [y/N]: ").strip().lower()
        if confirm not in ("y", "yes"):
            print("❌ Đã huỷ thao tác theo yêu cầu của đồng chí.")
            return

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    remote_ops = f"/tmp/vps_ops_pull_{timestamp}.db"
    local_backup = BASE_DIR / "backups" / f"before_pull_ops_{timestamp}.db"
    ssh = None

    remote_export_py = (
        "import hashlib, sqlite3, sys; from pathlib import Path; "
        "src, dst = Path(sys.argv[1]), Path(sys.argv[2]); "
        "c1 = sqlite3.connect(str(src), timeout=30.0); c2 = sqlite3.connect(str(dst)); "
        "c1.backup(c2, pages=200); c2.close(); c1.close(); "
        "c = sqlite3.connect(str(dst)); c.execute('PRAGMA foreign_keys=OFF;'); "
        "cur = c.cursor(); "
        "[cur.execute(f'DROP TRIGGER IF EXISTS \"{r[0]}\";') for r in cur.execute(\"SELECT name FROM sqlite_master WHERE type='trigger' AND (tbl_name IN ('so_van_ban','van_ban_chunks','van_ban_vectors','van_ban_lien_ket') OR name LIKE 'van_ban_%')\").fetchall()]; "
        "[cur.execute(f'DROP TABLE IF EXISTS \"{t}\";') for t in ('van_ban_fts','van_ban_fts_nodiacritic','van_ban_vectors','van_ban_chunks','van_ban_lien_ket','so_van_ban')]; "
        "c.commit(); c.execute('VACUUM;'); c.close(); "
        "h = hashlib.sha256(dst.read_bytes()).hexdigest(); "
        "print(f'{dst.stat().st_size}|{h}')"
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        local_ops = Path(tmp_dir) / f"vps_ops_pull_{timestamp}.db"
        try:
            print(f"\n>> [1/3] Kết nối SSH tới {args.host} và chụp nóng Phân vùng A (không dừng dịch vụ)...")
            ssh = _connect_ssh_client(args)
            remote_py = exec_remote_checked(
                ssh, f"if [ -x {REMOTE_PYTHON} ]; then echo {REMOTE_PYTHON}; else echo python3; fi"
            )
            import base64 as _b64
            b64_code = _b64.b64encode(remote_export_py.encode("utf-8")).decode("ascii")
            meta_out = exec_remote_checked(
                ssh,
                f"{remote_py} -c \"import base64, sys; exec(base64.b64decode('{b64_code}').decode('utf-8'))\" "
                f"'{REMOTE_DB_PATH}' '{remote_ops}'",
            )
            remote_size_s, remote_sha = meta_out.strip().splitlines()[-1].split("|", 1)
            print(f"  ✓ Đã chụp nóng Operational DB trên VPS: {int(remote_size_s)/1024:.1f} KB (SHA-256: {remote_sha[:12]}...)")

            print("\n>> [2/3] Tải gói Phân vùng A về máy cục bộ qua SFTP và xác thực SHA-256...")
            sftp = ssh.open_sftp()
            try:
                sftp.get(remote_ops, str(local_ops))
            finally:
                sftp.close()

            local_sha = sha256_file(local_ops)
            if local_sha != remote_sha:
                raise RuntimeError(f"Sai lệch SHA-256 sau khi tải SFTP: local={local_sha} != vps={remote_sha}")

            print("\n>> [3/3] Gộp Phân vùng A vào Local DB và kiểm chứng SHA-256 kho RAG cục bộ...")
            res = merge_ops_snapshot_into_local(LOCAL_DB_PATH, local_ops, backup_path=local_backup)
            for tbl, cnt in sorted(res["updated_tables"].items()):
                print(f"  • {tbl:<28}: {cnt} bản ghi")
            print(f"  ✓ Bản sao lưu Local trước khi gộp: {local_backup}")
            print("  ✓ Xác thực SHA-256 4 bảng RAG + 2 bảng ĐHTN cục bộ: NGUYÊN VẸN 100%.")
            print("\n🎉 KÉO PHÂN VÙNG A (VPS -> LOCAL) THÀNH CÔNG!")
        finally:
            if ssh is not None:
                try:
                    ssh.exec_command(f"rm -f '{remote_ops}'")
                except Exception:
                    pass
                ssh.close()


def main():
    args = parse_args()

    if args.pull_ops:
        pull_ops_from_vps(args)
        return

    print("=" * 76)
    print("   📤 ĐỒNG BỘ AN TOÀN KHO TRI THỨC RAG LÊN MÁY CHỦ VPS (LOCAL -> VPS)     ")
    print("=" * 76)
    print(f"🔹 Nguồn (Local DB):  {LOCAL_DB_PATH}")
    print(f"🔹 Đích (VPS DB):     {args.user}@{args.host}:{REMOTE_DB_PATH}")
    include_memory = args.sync_memory or args.memory_only
    skip_rag = args.memory_only
    scope_desc = (
        "CHỈ Trí nhớ Tổ chức (ORG facts + ACTIVE episodes; bảo toàn RAG & CADRE)"
        if skip_rag
        else "4 bảng RAG" + (" + so_nhiem_vu" if args.sync_tasks else "") + (" + Trí nhớ ORG" if include_memory else "")
    )
    print(f"🔹 Phạm vi ghi:       {scope_desc}")
    print("🔹 Bảo toàn nguyên vẹn: Danh bạ, Lịch sử nhắc, KPI, OTP, Session, Chat Log, Ký ức cá nhân CADRE")
    print("=" * 76)

    local_counts = inspect_local_rag(LOCAL_DB_PATH)
    print("\n>> [1/5] Thống kê kho RAG & Trí nhớ cục bộ hiện tại:")
    print(
        f"  • Văn bản (so_van_ban):      {local_counts['so_van_ban']}\n"
        f"  • Phân đoạn (chunks/FTS5):   {local_counts['van_ban_chunks']} / {local_counts['van_ban_fts']}\n"
        f"  • Liên kết (van_ban_lien_ket): {local_counts['van_ban_lien_ket']}\n"
        f"  • Chunk có vector embedding: {local_counts['with_embedding']}\n"
        f"  • Sự thật tổ chức (ORG):     {local_counts['org_facts']}\n"
        f"  • Kinh nghiệm ca (ACTIVE):   {local_counts['active_episodes']}"
    )

    if not skip_rag and local_counts["so_van_ban"] == 0 and not args.allow_empty:
        print("\n❌ Kho RAG cục bộ đang có 0 văn bản. Dừng để tránh xoá nhầm kho RAG trên VPS.")
        print("   (Nếu cố ý đồng bộ kho rỗng, truyền thêm cờ --allow-empty; nếu chỉ đẩy trí nhớ, dùng --memory-only)")
        sys.exit(1)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    with tempfile.TemporaryDirectory() as tmp_dir:
        staging_local = Path(tmp_dir) / f"rag_staging_{timestamp}.db"
        staging_counts, staging_sha = build_rag_staging_db(
            LOCAL_DB_PATH,
            staging_local,
            include_tasks=args.sync_tasks,
            include_memory=include_memory,
            skip_rag=skip_rag,
        )
        size_mb = staging_local.stat().st_size / (1024 * 1024)
        extra_notes = []
        if args.sync_tasks:
            extra_notes.append(f"so_nhiem_vu ({staging_counts.get('so_nhiem_vu', 0)} việc)")
        if include_memory:
            extra_notes.append(
                f"Trí nhớ ORG ({staging_counts.get('staging_org_facts', 0)} facts, {staging_counts.get('staging_episodes', 0)} episodes)"
            )
        extra_note = (" + " + " + ".join(extra_notes)) if extra_notes else ""
        label_base = "staging" if skip_rag else "staging 4 bảng RAG"
        print(f"\n>> [2/5] Đã đóng gói tệp {label_base}{extra_note} ({size_mb:.2f} MB, SHA-256: {staging_sha[:12]}...)")

        if args.dry_run:
            print("\n✅ [DRY-RUN] Kiểm tra đóng gói cục bộ thành công! Chưa tải dữ liệu lên VPS.")
            return

        if not args.yes:
            confirm = input("\n⚠️  Xác nhận thay thế 4 bảng RAG trên VPS (giữ nguyên dữ liệu nghiệp vụ khác)? [y/N]: ").strip().lower()
            if confirm not in ("y", "yes"):
                print("❌ Đã huỷ thao tác theo yêu cầu của đồng chí.")
                return

        remote_staging = f"/tmp/rag_staging_{timestamp}.db"
        remote_backup = f"{REMOTE_BACKUP_DIR}/before_rag_push_{timestamp}.db"
        service_stopped = False
        ssh = None

        try:
            print(f"\n>> [3/5] Đang kết nối SSH/SFTP tới {args.host}...")
            ssh = _connect_ssh_client(args)

            exec_remote_checked(ssh, f"mkdir -p {REMOTE_APP_DIR}/data {REMOTE_BACKUP_DIR}")

            # Đảm bảo lược đồ CSDL VPS đã khởi tạo trước khi hoán đổi
            remote_py = exec_remote_checked(
                ssh, f"if [ -x {REMOTE_PYTHON} ]; then echo {REMOTE_PYTHON}; else echo python3; fi"
            )
            exec_remote_checked(
                ssh,
                f"cd {REMOTE_APP_DIR} && {remote_py} -c \"from server.services.db_service import init_database; init_database()\"",
            )

            print("  • Tải tệp staging RAG lên VPS qua SFTP...")
            sftp = ssh.open_sftp()
            try:
                sftp.put(str(staging_local), remote_staging)
            finally:
                sftp.close()

            print("\n>> [4/5] Dừng tạm dịch vụ chuyenvienao, sao lưu DB VPS và hoán đổi 4 bảng RAG...")
            exec_remote_checked(ssh, "systemctl stop chuyenvienao")
            service_stopped = True

            merge_cmd = (
                f"{remote_py} -u - "
                f"'{REMOTE_DB_PATH}' '{remote_staging}' '{staging_sha}' '{remote_backup}'"
            )
            merge_out = exec_remote_checked(ssh, merge_cmd, stdin_payload=build_remote_merge_script())
            print(f"  ✓ Kết quả trên VPS: {merge_out}")
            print(f"  ✓ Bản sao lưu an toàn trước khi ghi: {remote_backup}")

            print("\n>> [5/5] Khởi động lại dịch vụ chuyenvienao và kiểm tra sức khoẻ...")
            exec_remote_checked(ssh, "systemctl start chuyenvienao")
            service_stopped = False
            time.sleep(2)
            health = exec_remote_checked(ssh, "curl -s http://127.0.0.1:8000/health || echo '{\"status\":\"unknown\"}'")
            print(f"  ✓ Trạng thái dịch vụ: {health}")

            print("\n" + "=" * 76)
            print("🎉 ĐỒNG BỘ KHO RAG LÊN VPS THÀNH CÔNG! DỮ LIỆU NGHIỆP VỤ VPS NGUYÊN VẸN 100%.")
            print("=" * 76)

        except Exception as ex:
            print(f"\n❌ Lỗi trong quá trình đồng bộ lên VPS: {ex}")
            if service_stopped:
                try:
                    exec_remote_checked(ssh, "systemctl start chuyenvienao")
                    print("  ℹ️ Đã khôi phục khởi động lại dịch vụ chuyenvienao trên VPS.")
                except Exception as restart_err:
                    print(f"  ⚠️ Không thể tự khởi động lại dịch vụ chuyenvienao: {restart_err}")
            sys.exit(1)
        finally:
            if ssh is not None:
                try:
                    ssh.exec_command(f"rm -f '{remote_staging}'")
                except Exception:
                    pass
                ssh.close()


if __name__ == "__main__":
    main()

