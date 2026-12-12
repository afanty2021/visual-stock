"""606ef38 mini_racer 单例补丁的离线锁测试（r4 评审 B-I3：四发变异全绿=零测试锁，本文件补四发）。

锁的四面（每发变异至少让一发变红）：
① 删补丁（import 期不再替换类）→ test_patch_identity 红（MiniRacer 还是原类）
② 改惰性（真实例不在 import 期建）→ test_import_time_construction 红。这是承重墙：
   akshare 在线程池里并发调用接口，惰性=并发构造=12-11 崩溃案的真实触发
   （两个构造在 V8 初始化窗口内交叠的竞态；r4 勘误：非「内存水位」）
③ 坏转发（__getattr__ 断）→ test_proxy_eval_roundtrip 红
④ 删幂等护栏 → test_patch_idempotent 红（重复打补丁会把 _real 换成替身套替身）
"""
import py_mini_racer

import avr.sources.akshare_source as akshare_source


def test_patch_identity():
    # import 本模块后，py_mini_racer.MiniRacer 已整体换成替身类
    assert py_mini_racer.MiniRacer is akshare_source._SharedMiniRacer


def test_import_time_construction():
    real = akshare_source._SharedMiniRacer._real
    assert real is not None  # import 期已建好真实例（改惰性的变异在此变红）
    assert type(real).__name__ == "MiniRacer"  # 是真实例，不是替身套替身


def test_proxy_eval_roundtrip():
    proxy = py_mini_racer.MiniRacer()  # akshare 视角的「新建」
    assert isinstance(proxy, akshare_source._SharedMiniRacer)
    assert proxy.eval("1 + 1") == 2  # 转发可用 + V8 存活冒烟


def test_shared_context():
    # akshare「每次新建」拿到的是同一底层 V8 上下文：一处声明、处处可读
    a = py_mini_racer.MiniRacer()
    b = py_mini_racer.MiniRacer()
    a.eval("var __avr_lock_test = 41; 0")
    assert b.eval("__avr_lock_test + 1") == 42


def test_patch_idempotent():
    before = akshare_source._SharedMiniRacer._real
    akshare_source._patch_mini_racer_singleton()  # 第二次调用必须走幂等护栏原路返回
    assert akshare_source._SharedMiniRacer._real is before
    assert py_mini_racer.MiniRacer is akshare_source._SharedMiniRacer


def test_patch_marks_module_attribute():
    # r4 B-M1：幂等标记在 py_mini_racer 模块属性上（类身份比较在模块重执行时恒 False）
    assert getattr(py_mini_racer, "_avr_singleton_patched", False) is True


def test_proxy_context_manager():
    # r4 B-M2：with 协议取类型上的 __enter__/__exit__，替身不转发会 TypeError
    with py_mini_racer.MiniRacer() as p:
        assert p.eval("6 * 7") == 42
