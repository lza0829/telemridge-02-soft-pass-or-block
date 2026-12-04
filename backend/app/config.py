import os
from pathlib import Path


def _resolve_db_path() -> str:
    env_path = os.environ.get("TELEMRIDGE_DB")
    if env_path:
        return env_path
    # 容器 / docker-compose 中显式挂载到 /data。
    container_path = "/data/telemridge.db"
    if os.path.isdir("/data") or os.geteuid() == 0:
        return container_path
    # 本地直接运行（无 /data 挂载、非 root）时，落到仓库根 data/，
    # 与 docker-compose.yml 的 ./data:/data 绑定源保持同一位置。
    repo_data = Path(__file__).resolve().parents[2] / "data" / "telemridge.db"
    return str(repo_data)


DB_PATH = _resolve_db_path()
