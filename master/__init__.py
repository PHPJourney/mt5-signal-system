"""
Master Server Module
Signal sender for MT5 trading system
"""

__all__ = ['MasterSignalSender']


def __getattr__(name):
    if name == 'MasterSignalSender':
        from .signal_sender import MasterSignalSender
        return MasterSignalSender
    raise AttributeError(name)
