#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/reindex_multivector.py
==============================
Công cụ Reindex Multi-Vector Parent Retrieval an toàn cho kho RAG Văn phòng Đảng uỷ xã Công Hải:
1. Tự động sao lưu CSDL `data/chuyen_vien_ao.db` vào `backups/` bằng `sqlite3.backup()` trước khi ghi.
2. Đồng nhất taxonomy cũ (`LONG_TERM_DIRECTIVE -> CORE_DIRECTIVE`, `ANNUAL_ASSESSMENT -> THEMATIC_CASE`)
   trong `so_van_ban`.
3. Khởi tạo/kiểm tra bảng `van_ban_vectors` và đồng bộ bảng FTS5 không dấu `van_ban_fts_nodiacritic`.
4. Giữ nguyên 100% Parent chunks toàn văn trong `van_ban_chunks`; băm sub-window ~4.500 ký tự
   phủ kín 100% độ dài văn bản (xoá điểm mù 44,4% văn bản > 8.000 ký tự).
5. Sinh vector 3.072 chiều qua `gemini-embedding-001` với `taskType="RETRIEVAL_DOCUMENT"` bằng
   batch API (`batchEmbedContents`) siêu tốc và nạp vào `van_ban_vectors`.
6. Nếu không có `GEMINI_API_KEY` hoặc mất mạng: dừng an toàn, bảo toàn nguyên vẹn `van_ban_chunks.embedding`
   để chế độ fallback hoạt động mượt mà 100%.

Cách chạy:
    python scripts/reindex_multivector.py
    python scripts/reindex_multivector.py --force --batch-size 25
    python scripts/reindex_multivector.py --dry-run
"""

import argparse
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

# Thêm thư mục gốc vào PYTHONPATH
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from server.config import BASE_DIR
from server.logger import get_logger
from server.services import db_service, embedding_service

logger = get_logger("reindex_multivector")


def backup_database() -> Path:
    """Sao lưu nguyên vẹn CSDL SQLite WAL vào thư mục `backups/` trước khi reindex."""
    backup_dir = BASE_DIR / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst_path = backup_dir / f"chuyen_vien_ao_pre_multivector_{ts}.db"

    src = sqlite3.connect(str(db_service.DB_FILE), timeout=30.0)
    dst = sqlite3.connect(str(dst_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    size_mb = dst_path.stat().st_size / (1024 * 1024)
    print(f"[BACKUP] Đã sao lưu CSDL an toàn tới: {dst_path} ({size_mb:.2f} MB)")
    return dst_path


def migrate_legacy_taxonomy() -> Tuple[int, int]:
    """Chuẩn hoá các nhãn vòng đời cũ trong `so_van_ban` sang 6 nhóm chuẩn."""
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE so_van_ban SET nhom_vong_doi = 'CORE_DIRECTIVE' WHERE nhom_vong_doi = 'LONG_TERM_DIRECTIVE';")
        c1 = cur.rowcount
        cur.execute("UPDATE so_van_ban SET nhom_vong_doi = 'THEMATIC_CASE' WHERE nhom_vong_doi = 'ANNUAL_ASSESSMENT';")
        c2 = cur.rowcount
    if c1 or c2:
        print(f"[MIGRATE] Đã chuẩn hoá taxonomy: LONG_TERM_DIRECTIVE->CORE_DIRECTIVE ({c1}), ANNUAL_ASSESSMENT->THEMATIC_CASE ({c2})")
    return c1, c2


def reindex_multivector(
    force: bool = False,
    dry_run: bool = False,
    batch_size: int = 8,
    max_chars: int = 4500,
    limit: int = 0,
    no_backup: bool = False,
    core_only: bool = False,
    delay: float = 2.0,
    so_hieu_list: List[str] = None,
) -> Dict[str, Any]:
    """Thực thi quy trình reindex Multi-Vector 3.072 chiều cho toàn bộ Parent chunks."""
    t_start = time.time()

    # 1. Sao lưu CSDL trước khi thay đổi
    if not dry_run and not no_backup and db_service.DB_FILE.exists():
        backup_database()

    # 2. Đảm bảo lược đồ mới nhất (van_ban_vectors + van_ban_fts_nodiacritic)
    db_service.init_database()

    if not dry_run:
        migrate_legacy_taxonomy()
        fts_synced = db_service.sync_fts_nodiacritic()
        print(f"[FTS5] Đã đồng bộ {fts_synced} bản ghi sang van_ban_fts_nodiacritic.")

    # 3. Quét danh sách Parent chunks cần lập chỉ mục Multi-Vector
    with db_service.get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT c.chunk_id, c.doc_id, vb.so_hieu_vb, vb.trich_yeu, vb.nhom_vong_doi,
                   c.context_header, c.chunk_text,
                   (SELECT COUNT(*) FROM van_ban_vectors v WHERE v.chunk_id = c.chunk_id AND v.embedding_dim = 3072) AS vec_cnt
            FROM van_ban_chunks c
            JOIN so_van_ban vb ON c.doc_id = vb.doc_id
            WHERE vb.trang_thai_hieu_luc NOT IN ('BI_THAY_THE', 'HET_HIEU_LUC', 'BI_BAI_BO')
            ORDER BY
                CASE WHEN vb.nhom_vong_doi = 'CORE_DIRECTIVE' THEN 0 ELSE 1 END ASC,
                CASE WHEN length(c.chunk_text) > 8000 THEN 0 ELSE 1 END ASC,
                length(c.chunk_text) DESC,
                c.chunk_id ASC;
        """)
        rows = [dict(r) for r in cur.fetchall()]

    if core_only:
        rows = [r for r in rows if r["nhom_vong_doi"] == "CORE_DIRECTIVE"]
    if so_hieu_list:
        wanted = {s.strip().upper() for s in so_hieu_list if s.strip()}
        rows = [r for r in rows if (r["so_hieu_vb"] or "").strip().upper() in wanted]

    if limit and limit > 0:
        rows = rows[:limit]

    to_process = rows if force else [r for r in rows if r["vec_cnt"] == 0]

    # Chuẩn bị danh sách sub-windows cho toàn bộ chunks cần xử lý
    jobs: List[Dict[str, Any]] = []
    total_sub_windows = 0
    long_docs_count = 0

    for r in to_process:
        raw_txt = r["chunk_text"] or ""
        if len(raw_txt) > 8000:
            long_docs_count += 1
        hdr = r["context_header"] or f"[{r['so_hieu_vb']} | {r['trich_yeu']}]"
        sub_windows = db_service.split_text_for_multivector(
            chunk_text=raw_txt,
            context_header=hdr,
            max_chars=max_chars,
        )
        total_sub_windows += len(sub_windows)
        jobs.append({
            "chunk_id": r["chunk_id"],
            "doc_id": r["doc_id"],
            "so_hieu_vb": r["so_hieu_vb"],
            "trich_yeu": r["trich_yeu"],
            "sub_windows": sub_windows,
        })

    print("=" * 72)
    print("THỐNG KÊ KẾ HOẠCH REINDEX MULTI-VECTOR (3.072 CHIỀU - RETRIEVAL_DOCUMENT)")
    print(f"- Tổng Parent chunks đang hiệu lực:   {len(rows)}")
    print(f"- Số Parent chunks cần reindex:       {len(jobs)} (trong đó > 8.000 ký tự: {long_docs_count})")
    print(f"- Tổng sub-windows sẽ sinh vector:    {total_sub_windows} (~{max_chars} ký tự/đoạn)")
    print("=" * 72)

    if dry_run or not jobs:
        return {
            "total_chunks": len(rows),
            "processed_chunks": 0,
            "total_vectors_written": 0,
            "dry_run": dry_run,
            "elapsed_sec": round(time.time() - t_start, 2),
        }

    # Kiểm tra nhanh kết nối Gemini API trước khi chạy cả lô (chặn không xoá dữ liệu nếu offline)
    if not embedding_service._has_valid_gemini_key():
        print("[WARN] Không tìm thấy GEMINI_API_KEY hợp lệ. Bỏ qua sinh Multi-Vector; hệ thống vẫn fallback mượt trên van_ban_chunks.embedding.")
        return {
            "total_chunks": len(rows),
            "processed_chunks": 0,
            "total_vectors_written": 0,
            "skipped_reason": "missing_gemini_api_key",
            "elapsed_sec": round(time.time() - t_start, 2),
        }

    probe_blob, probe_model, probe_dim = embedding_service.get_embedding_with_meta(
        "Kiểm tra kết nối Gemini Embedding 3072 chiều",
        timeout=10.0,
        task_type=embedding_service.TASK_TYPE_DOCUMENT,
        allow_ollama_fallback=False,
    )
    if not probe_blob or probe_dim != 3072:
        print(f"[WARN] Gemini Embedding API không sẵn sàng (dim={probe_dim}). Dừng an toàn; fallback van_ban_chunks.embedding vẫn giữ nguyên.")
        return {
            "total_chunks": len(rows),
            "processed_chunks": 0,
            "total_vectors_written": 0,
            "skipped_reason": "gemini_api_unavailable",
            "elapsed_sec": round(time.time() - t_start, 2),
        }

    print(f"[OK] Đã xác thực Gemini Embedding: model={probe_model}, dim={probe_dim} (taskType=RETRIEVAL_DOCUMENT)")

    # Xử lý theo nhóm chunks sao cho mỗi lô có ~batch_size sub-windows, ghi SQLite ngay sau mỗi lô (resumable!)
    written_chunks = 0
    written_vectors = 0
    vectors_fail = 0
    processed_sub = 0

    job_idx = 0
    while job_idx < len(jobs):
        group_jobs: List[Dict[str, Any]] = []
        group_flat: List[Tuple[int, int, str, str, str]] = []
        while job_idx < len(jobs):
            j = jobs[job_idx]
            if group_jobs and len(group_flat) + len(j["sub_windows"]) > max(batch_size, 1):
                break
            group_jobs.append(j)
            for sw in j["sub_windows"]:
                group_flat.append((
                    j["chunk_id"],
                    sw["sub_index"],
                    j["doc_id"],
                    f"{j['so_hieu_vb']} - {sw['section_label']}",
                    sw["text"],
                ))
            job_idx += 1

        # Gọi batchEmbedContents cho các sub-windows của nhóm (chia nhỏ nếu 1 siêu văn bản > batch_size)
        chunk_vecs: Dict[int, List[Dict[str, Any]]] = {j["chunk_id"]: [] for j in group_jobs}
        chunk_doc_map: Dict[int, str] = {j["chunk_id"]: j["doc_id"] for j in group_jobs}

        t_b = time.time()
        batch_ok = 0
        for s_off in range(0, len(group_flat), max(1, batch_size)):
            sub_slice = group_flat[s_off:s_off + max(1, batch_size)]
            texts = [x[4] for x in sub_slice]
            titles = [x[3] for x in sub_slice]
            emb_results = embedding_service.get_embeddings_batch(
                texts=texts,
                timeout=40.0,
                task_type=embedding_service.TASK_TYPE_DOCUMENT,
                titles=titles,
                batch_size=len(texts),
                allow_ollama_fallback=False,
            )
            for (cid, sub_idx, did, title_lbl, _txt), (blob, model_name, dim) in zip(sub_slice, emb_results):
                sec_lbl = title_lbl.split(" - ", 1)[1] if " - " in title_lbl else title_lbl
                if blob and dim == 3072:
                    chunk_vecs[cid].append({
                        "sub_index": sub_idx,
                        "section_label": sec_lbl[:120],
                        "embedding": blob,
                        "embedding_dim": dim,
                        "embedding_model": model_name or "gemini-embedding-001",
                    })
                    batch_ok += 1
                else:
                    vectors_fail += 1
            if s_off + batch_size < len(group_flat) and delay > 0:
                time.sleep(delay)

        dur_b = time.time() - t_b
        processed_sub += len(group_flat)

        # Ghi ngay lô vừa hoàn thành vào SQLite (resumable nếu mất mạng giữa chừng)
        with db_service.get_db_connection() as conn:
            cur = conn.cursor()
            for cid, vec_list in chunk_vecs.items():
                if not vec_list:
                    continue
                did = chunk_doc_map[cid]
                cur.execute("DELETE FROM van_ban_vectors WHERE chunk_id = ?;", (cid,))
                for v in vec_list:
                    cur.execute("""
                    INSERT INTO van_ban_vectors (
                        chunk_id, doc_id, section_label, sub_index, embedding, embedding_dim, embedding_model
                    ) VALUES (?, ?, ?, ?, ?, ?, ?);
                    """, (
                        cid, did, v["section_label"], v["sub_index"],
                        v["embedding"], v["embedding_dim"], v["embedding_model"],
                    ))
                    written_vectors += 1
                cur.execute(
                    "UPDATE van_ban_chunks SET embedding_dim = 3072, embedding_model = ? WHERE chunk_id = ?;",
                    (vec_list[0]["embedding_model"], cid),
                )
                written_chunks += 1

        print(f"  [Progress {processed_sub}/{total_sub_windows} sub-vecs | {written_chunks}/{len(jobs)} chunks] OK {batch_ok}/{len(group_flat)} ({dur_b:.2f}s)", flush=True)
        if delay > 0:
            time.sleep(delay)

    db_service.invalidate_vector_cache()
    elapsed = round(time.time() - t_start, 2)

    print("\n" + "=" * 72)
    print("HOÀN TẤT REINDEX MULTI-VECTOR PARENT RETRIEVAL (3.072 CHIỀU):")
    print(f"- Số Parent chunks đã phủ Multi-Vector: {written_chunks}/{len(jobs)}")
    print(f"- Tổng số sub-vectors ghi vào DB:       {written_vectors} (thất bại: {vectors_fail})")
    print(f"- Thời gian thực hiện:                  {elapsed:.2f}s")
    print("=" * 72)

    return {
        "total_chunks": len(rows),
        "processed_chunks": written_chunks,
        "total_vectors_written": written_vectors,
        "vectors_failed": vectors_fail,
        "elapsed_sec": elapsed,
    }


def main():
    parser = argparse.ArgumentParser(description="Reindex Multi-Vector 3.072 chiều cho Hybrid RAG Đảng uỷ xã Công Hải")
    parser.add_argument("--force", action="store_true", help="Sinh lại Multi-Vector cho cả những chunk đã có vector")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ thống kê số sub-windows mà không ghi DB")
    parser.add_argument("--batch-size", type=int, default=10, help="Số sub-windows mỗi lô batchEmbedContents (mặc định 10)")
    parser.add_argument("--max-chars", type=int, default=4500, help="Độ dài tối đa mỗi sub-window (mặc định 4500)")
    parser.add_argument("--limit", type=int, default=0, help="Giới hạn số chunk xử lý (0 = toàn bộ)")
    parser.add_argument("--core-only", action="store_true", help="Chỉ reindex nhóm CORE_DIRECTIVE")
    parser.add_argument("--so-hieu", type=str, default="", help="Danh sách số hiệu cần reindex, cách nhau bằng dấu phẩy")
    parser.add_argument("--delay", type=float, default=2.0, help="Độ trễ giữa các lô để tránh rate limit (giây)")
    parser.add_argument("--no-backup", action="store_true", help="Bỏ qua bước sao lưu DB (chỉ dùng khi đã sao lưu)")
    args = parser.parse_args()

    so_list = [s.strip() for s in args.so_hieu.split(",") if s.strip()] if args.so_hieu else None
    reindex_multivector(
        force=args.force,
        dry_run=args.dry_run,
        batch_size=args.batch_size,
        max_chars=args.max_chars,
        limit=args.limit,
        no_backup=args.no_backup,
        core_only=args.core_only,
        delay=args.delay,
        so_hieu_list=so_list,
    )


if __name__ == "__main__":
    main()
