"""TradeMind MT5 - 喊单管理客户端入口"""
import sys

sys.argv = [sys.argv[0], '--mode', 'master'] + sys.argv[1:]

from mt5_manager import main

if __name__ == "__main__":
    main()
