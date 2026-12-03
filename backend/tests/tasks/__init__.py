"""Tests for background tasks.

Tasks are invoked directly with ``.run()`` inside an injectable scope, mirroring
the worker's executor. These tests cover task behavior such as eager loading,
message rendering, and error propagation; queue dispatch and worker wiring are
covered in :mod:`tests.dependencies.test_tasks`.

"""
