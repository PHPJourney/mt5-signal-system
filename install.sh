#!/bin/bash
# MT5 Signal System - macOS Installation Script

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo "============================================"
echo "  MT5 Signal System - macOS Installer"
echo "============================================"
echo ""

INSTALL_DIR="/Applications/MT5SignalSystem"
if [ "$EUID" -ne 0 ]; then
    echo -e "${YELLOW}Note: Installing to user home directory (need sudo for /Applications)${NC}"
    INSTALL_DIR="$HOME/Applications/MT5SignalSystem"
fi

read -p "Installation directory [$INSTALL_DIR]: " user_dir
if [ -n "$user_dir" ]; then
    INSTALL_DIR="$user_dir"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APPS=("TradeMind 统一管理.app" "TradeMind 喊单管理.app" "TradeMind 跟单管理.app")
LEGACY_APPS=("MT5_Manager.app" "MT5_Master_Panel.app" "MT5_Slave_Panel.app")

FOUND_DIST=""
for cand in "$SCRIPT_DIR/dist" "$SCRIPT_DIR"; do
    for app_name in "${APPS[@]}"; do
        if [ -d "$cand/$app_name" ]; then
            FOUND_DIST="$cand"
            break 2
        fi
    done
done

if [ -z "$FOUND_DIST" ]; then
    echo -e "${RED}Error: no macOS app found in $SCRIPT_DIR. Please build first.${NC}"
    exit 1
fi
DIST_DIR="$FOUND_DIST"

mkdir -p "$INSTALL_DIR"

for legacy in "${LEGACY_APPS[@]}"; do
    rm -rf "$INSTALL_DIR/$legacy"
done

for app_name in "${APPS[@]}"; do
    if [ -d "$DIST_DIR/$app_name" ]; then
        rm -rf "$INSTALL_DIR/$app_name"
        cp -R "$DIST_DIR/$app_name" "$INSTALL_DIR/"
        echo -e "${GREEN}✓ Installed: $app_name${NC}"
    fi
done

for service_exe in MT5_Master.exe MT5_Slave.exe; do
    if [ -f "$DIST_DIR/$service_exe" ]; then
        cp "$DIST_DIR/$service_exe" "$INSTALL_DIR/"
        echo -e "${GREEN}✓ Installed: $service_exe (Wine runtime)${NC}"
    fi
done

CONFIG_SRC="$DIST_DIR/config"
[ -d "$CONFIG_SRC" ] || CONFIG_SRC="$SCRIPT_DIR/config"
if [ -d "$CONFIG_SRC" ]; then
    mkdir -p "$INSTALL_DIR/config"
    cp -R "$CONFIG_SRC/"* "$INSTALL_DIR/config/" 2>/dev/null || true
    echo -e "${GREEN}✓ Installed: Configuration files${NC}"
fi

for doc in README.md QUICKSTART.md; do
    if [ -f "$SCRIPT_DIR/$doc" ]; then
        cp "$SCRIPT_DIR/$doc" "$INSTALL_DIR/"
        echo -e "${GREEN}✓ Installed: $doc${NC}"
    fi
done

cat > "$INSTALL_DIR/start_manager.sh" << 'EOF'
#!/bin/bash
cd "$(dirname "$0")"
for app in "TradeMind 统一管理.app" "TradeMind 喊单管理.app" "TradeMind 跟单管理.app" "MT5_Manager.app" "MT5_Master_Panel.app" "MT5_Slave_Panel.app"; do
    if [ -d "$app" ]; then
        open "$app"
        exit 0
    fi
done
echo "未找到已安装的 TradeMind MT5 应用"
EOF
chmod +x "$INSTALL_DIR/start_manager.sh"

if [ -d "$INSTALL_DIR/TradeMind 喊单管理.app" ]; then
    cat > "$INSTALL_DIR/start_master.sh" << 'EOF'
#!/bin/bash
cd "$(dirname "$0")"
open "TradeMind 喊单管理.app"
EOF
    chmod +x "$INSTALL_DIR/start_master.sh"
fi

if [ -d "$INSTALL_DIR/TradeMind 跟单管理.app" ]; then
    cat > "$INSTALL_DIR/start_slave.sh" << 'EOF'
#!/bin/bash
cd "$(dirname "$0")"
open "TradeMind 跟单管理.app"
EOF
    chmod +x "$INSTALL_DIR/start_slave.sh"
fi

echo ""
echo "============================================"
echo -e "${GREEN}Installation complete!${NC}"
echo "============================================"
echo ""
echo "Installed to: $INSTALL_DIR"
echo ""
echo "To launch:"
echo "  $INSTALL_DIR/start_manager.sh"
[ -f "$INSTALL_DIR/start_master.sh" ] && echo "  $INSTALL_DIR/start_master.sh   (喊单管理)"
[ -f "$INSTALL_DIR/start_slave.sh" ] && echo "  $INSTALL_DIR/start_slave.sh    (跟单管理)"
echo ""
