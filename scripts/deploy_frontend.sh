#!/bin/bash
# 前端构建部署（阶段6 固化）：build → 清空 static/assets → 拷贝新产物。
# 之前手拷从不清旧文件，assets 里会积累多个 hash 版本（P 部署小坑）。
set -e
cd "$(dirname "$0")/.."
echo "· npm run build"
cd frontend && npm run build
cd ..
echo "· 清理旧产物并部署"
rm -f app/static/assets/*
cp frontend/dist/index.html app/static/
cp frontend/dist/assets/* app/static/assets/
echo "✓ 部署完成："
ls app/static/assets/ | sed 's/^/  /'
