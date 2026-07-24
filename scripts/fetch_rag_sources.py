"""按审核清单离线收集并校验 RAG 官方原始资料。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx


_HTTP_DOWNLOAD_ATTEMPTS = 3


class SourceIntegrityError(ValueError):
    """表示下载内容与审核清单的 SHA-256 不一致。"""


class SourceManifestError(ValueError):
    """表示 RAG 原始资料清单不符合固定格式。"""


class SourceDownloadError(RuntimeError):
    """表示官方资料在有限重试后仍无法下载。"""


@dataclass(frozen=True)
class SourceManifestEntry:
    """表示一条允许离线收集的官方原始资料。"""

    source_id: str
    organization: str
    title: str
    version: str
    url: str
    license: str
    file_name: str
    sha256: str
    recorded_at: str


@dataclass(frozen=True)
class CollectedSource:
    """表示一份已经通过哈希校验的本地原始资料。"""

    source_id: str
    version: str
    file_path: str
    sha256: str
    verified: bool
    downloaded: bool


@dataclass(frozen=True)
class SourceCollectionReport:
    """表示一次原始资料收集的可持久化结果。"""

    generated_at: str
    sources: list[CollectedSource]

    def to_dict(self) -> dict[str, object]:
        """把收集结果转换为可写入 JSON 的字典。"""
        return {
            "generated_at": self.generated_at,
            "sources": [asdict(source) for source in self.sources],
        }


def _read_manifest(manifest_path: Path) -> list[SourceManifestEntry]:
    """读取并验证只允许官方 HTTPS 资料的清单。"""
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise SourceManifestError(f"找不到 RAG 原始资料清单：{manifest_path}") from error
    except json.JSONDecodeError as error:
        raise SourceManifestError(f"RAG 原始资料清单不是有效 JSON：{manifest_path}") from error

    raw_sources = payload.get("sources") if isinstance(payload, dict) else None
    if not isinstance(raw_sources, list) or not raw_sources:
        raise SourceManifestError("RAG 原始资料清单必须包含非空 sources 数组。")

    entries: list[SourceManifestEntry] = []
    required_fields = {
        "source_id",
        "organization",
        "title",
        "version",
        "url",
        "license",
        "file_name",
        "sha256",
        "recorded_at",
    }
    for index, raw_source in enumerate(raw_sources, start=1):
        if not isinstance(raw_source, dict) or set(raw_source) != required_fields:
            raise SourceManifestError(f"第 {index} 条资料必须且只能包含固定字段：{sorted(required_fields)}")
        if not all(isinstance(raw_source[field], str) and raw_source[field].strip() for field in required_fields):
            raise SourceManifestError(f"第 {index} 条资料含有空字段。")
        parsed_url = urlparse(raw_source["url"])
        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise SourceManifestError(f"第 {index} 条资料只能使用 HTTPS URL。")
        file_name = raw_source["file_name"]
        if Path(file_name).name != file_name or file_name in {".", ".."}:
            raise SourceManifestError(f"第 {index} 条资料的 file_name 不能包含目录。")
        sha256 = raw_source["sha256"].lower()
        if len(sha256) != 64 or any(character not in "0123456789abcdef" for character in sha256):
            raise SourceManifestError(f"第 {index} 条资料的 SHA-256 格式无效。")
        entries.append(
            SourceManifestEntry(
                source_id=raw_source["source_id"],
                organization=raw_source["organization"],
                title=raw_source["title"],
                version=raw_source["version"],
                url=raw_source["url"],
                license=raw_source["license"],
                file_name=file_name,
                sha256=sha256,
                recorded_at=raw_source["recorded_at"],
            )
        )
    return entries


def _download_bytes(url: str) -> bytes:
    """通过 HTTPS 下载一份清单允许的原始资料。"""
    last_error: httpx.TransportError | None = None
    for _attempt in range(_HTTP_DOWNLOAD_ATTEMPTS):
        try:
            response = httpx.get(
                url,
                headers={"User-Agent": "SecurityEventAgentRagSourceCollector/1.0"},
                timeout=60,
                follow_redirects=True,
            )
            response.raise_for_status()
            return response.content
        except httpx.TransportError as error:
            last_error = error
    raise SourceDownloadError(f"无法下载官方资料：{url}") from last_error


def _sha256(content: bytes) -> str:
    """计算字节内容的 SHA-256 十六进制摘要。"""
    return hashlib.sha256(content).hexdigest()


def _write_verified_file(target_path: Path, content: bytes) -> None:
    """把已校验内容原子写入目标资料文件。"""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(prefix=f".{target_path.name}.", suffix=".tmp", dir=target_path.parent)
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(file_descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary_path.replace(target_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def _write_report(report_path: Path, report: SourceCollectionReport) -> None:
    """原子写入一次资料收集的 JSON 报告。"""
    encoded = json.dumps(report.to_dict(), ensure_ascii=False, indent=2).encode("utf-8")
    _write_verified_file(report_path, encoded)


def fetch_rag_sources(
    manifest_path: Path,
    output_dir: Path,
    *,
    report_path: Path | None = None,
    downloader: Callable[[str], bytes] | None = None,
) -> SourceCollectionReport:
    """下载清单资料并仅在 SHA-256 匹配后保存到本地目录。"""
    collected_sources: list[CollectedSource] = []
    fetch = downloader or _download_bytes
    for entry in _read_manifest(manifest_path):
        target_path = output_dir / entry.file_name
        if target_path.exists():
            existing_hash = _sha256(target_path.read_bytes())
            if existing_hash != entry.sha256:
                raise SourceIntegrityError(f"{entry.source_id} 的已有文件 SHA-256 与清单不一致。")
            collected_sources.append(
                CollectedSource(
                    source_id=entry.source_id,
                    version=entry.version,
                    file_path=str(target_path),
                    sha256=existing_hash,
                    verified=True,
                    downloaded=False,
                )
            )
            continue

        content = fetch(entry.url)
        actual_hash = _sha256(content)
        if actual_hash != entry.sha256:
            raise SourceIntegrityError(
                f"{entry.source_id} 的 SHA-256 校验失败：期望 {entry.sha256}，实际 {actual_hash}。"
            )
        _write_verified_file(target_path, content)
        collected_sources.append(
            CollectedSource(
                source_id=entry.source_id,
                version=entry.version,
                file_path=str(target_path),
                sha256=actual_hash,
                verified=True,
                downloaded=True,
            )
        )

    report = SourceCollectionReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        sources=collected_sources,
    )
    if report_path is not None:
        _write_report(report_path, report)
    return report


def _parse_arguments() -> argparse.Namespace:
    """解析离线资料收集脚本的命令行参数。"""
    parser = argparse.ArgumentParser(description="下载并校验 RAG 官方原始资料")
    parser.add_argument("--manifest", type=Path, required=True, help="审核后的资料清单 JSON")
    parser.add_argument("--output", type=Path, required=True, help="已校验原始资料输出目录")
    parser.add_argument("--report", type=Path, required=True, help="资料收集报告 JSON")
    return parser.parse_args()


def main() -> None:
    """执行一次手动触发的 RAG 官方资料收集。"""
    arguments = _parse_arguments()
    report = fetch_rag_sources(arguments.manifest, arguments.output, report_path=arguments.report)
    print(f"已校验并留档 {len(report.sources)} 份 RAG 官方原始资料：{arguments.report}")


if __name__ == "__main__":
    main()
