"""将 BGE 重排模型下载到应用实际读取的目录。"""
import os
from pathlib import Path

from dotenv import load_dotenv


def download(model_id: str, variable: str) -> Path:
    root = Path(__file__).resolve().parents[2]
    load_dotenv(root / ".env")
    target = os.getenv(variable, "").strip()
    if not target:
        raise SystemExit(f"请在 .env 中设置 {variable}")
    directory = root / Path(target).expanduser()
    # 只在显式运行下载命令时联网，不改动应用的离线配置。
    os.environ["MODELSCOPE_OFFLINE"] = "0"
    from modelscope.hub.snapshot_download import snapshot_download

    snapshot_download(model_id=model_id, local_dir=str(directory),
                      ignore_patterns=["onnx/*", "onnx/**", "*.onnx", "*.onnx_data"])
    if not (directory / "config.json").is_file() or not any(
        (directory / name).is_file() for name in ("model.safetensors", "pytorch_model.bin")
    ):
        raise SystemExit(f"下载不完整，请检查 {directory} 后重试")
    print("下载完成，模型目录：", directory)
    return directory


if __name__ == "__main__":
    download("BAAI/bge-reranker-large", "BGE_RERANKER_LARGE")
