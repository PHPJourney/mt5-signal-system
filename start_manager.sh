#!/bin/bash
# MT5 Signal System - macOS Client Launcher

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

for base in "$SCRIPT_DIR" "$SCRIPT_DIR/dist"; do
    for app in "TradeMind 统一管理.app" "TradeMind 喊单管理.app" "TradeMind 跟单管理.app" MT5_Manager.app MT5_Master_Panel.app MT5_Slave_Panel.app; do
        if [ -d "$base/$app" ]; then
            open "$base/$app"
            exit 0
        fi
    done
done

echo "========================================"
echo "  MT5 Signal System - Management Panel"
echo "========================================"
echo ""
echo "[信息] 未找到已打包的 .app，改用源码启动管理面板"
python3 "$SCRIPT_DIR/mt5_manager.py"
