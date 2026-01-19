#!/bin/bash

# 切换到脚本所在目录
cd "$(dirname "$0")"

# 创建虚拟环境（首次运行）
if [ ! -d "venv" ]; then
    echo "创建虚拟环境..."
    python3 -m venv venv
    source venv/bin/activate
    pip install --upgrade pip
    pip install -r requirements.txt
else
    source venv/bin/activate
fi

# 检查 .env 文件
if [ ! -f ".env" ]; then
    echo "错误: .env 文件不存在"
    echo "请复制 .env.example 为 .env 并配置参数"
    exit 1
fi

# 启动服务
echo "启动 Claude Agent 后端服务..."
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
