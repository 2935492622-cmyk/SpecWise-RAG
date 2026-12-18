"""按需连接对象存储。桶的访问策略由部署方管理。"""
from threading import Lock

from minio import Minio
from urllib3 import PoolManager, Retry, Timeout

from app.conf.minio_config import minio_config
from app.core.logger import logger

_client = None
_lock = Lock()


def get_minio_client():
    global _client
    with _lock:
        if _client is not None:
            return _client
        try:
            client = Minio(
                endpoint=minio_config.endpoint,
                access_key=minio_config.access_key,
                secret_key=minio_config.secret_key,
                secure=minio_config.minio_secure,
                http_client=PoolManager(timeout=Timeout(connect=3, read=60),
                                        retries=Retry(total=1)),
            )
            bucket = minio_config.bucket_name
            if not client.bucket_exists(bucket):
                client.make_bucket(bucket)
            _client = client
        except Exception as exc:
            logger.warning("MinIO 初始化失败，暂用本地文件保存 ({})", type(exc).__name__)
        return _client
