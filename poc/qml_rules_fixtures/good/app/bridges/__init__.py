"""正例：桥包。

本包**保持零 import**：没有 Qt 的环境（只跑 services 单元测试的进程）也会枚举到它，
顶层 import PySide6 会让"import 一个包名就要求装 Qt"。
"""

__all__: list = []
