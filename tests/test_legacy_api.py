'''旧 API 的测试辅助。'''
from contextlib import contextmanager
import warnings


@contextmanager
def no_warnings():
    '''将 UserWarning 及其子类（包括 TablePicWarning）作为异常处理。'''
    with warnings.catch_warnings():
        warnings.simplefilter('error', UserWarning)
        yield
