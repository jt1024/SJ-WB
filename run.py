"""一条命令启动： python run.py"""
from __future__ import annotations

import uvicorn

from app import config


def main() -> None:
    print(f"资讯库启动中： http://{config.HOST}:{config.PORT}")
    print("首个注册用户自动成为管理员；模型密钥与推送渠道请填 .env 或在后台配置。")
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, log_level="info")


if __name__ == "__main__":
    main()
