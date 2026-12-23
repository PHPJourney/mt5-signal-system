"""
Slave Server Module
Signal receiver and trade executor for MT5 trading system
"""

__all__ = ['SlaveSignalReceiver', 'SymbolMapper', 'RiskManager']


def __getattr__(name):
    if name == 'SlaveSignalReceiver':
        from .signal_receiver import SlaveSignalReceiver
        return SlaveSignalReceiver
    if name == 'SymbolMapper':
        from .symbol_mapper import SymbolMapper
        return SymbolMapper
    if name == 'RiskManager':
        from .risk_manager import RiskManager
        return RiskManager
    raise AttributeError(name)
