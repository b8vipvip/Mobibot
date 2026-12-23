# Python 编辑器中的 SDK 补全

点击「SDK 补全与帮助」或按 Ctrl+Space，输入方法名或中文用途。选择条目后可查看当前安装版本的参数、默认值和说明。双击或点击「插入调用」写入代码，按 Esc 取消。若输入法占用快捷键，请使用工具栏按钮。

例如输入 `phone.ta` 后打开补全，选择 `phone.tap`，在括号内填写两个像素坐标。已有的紧邻括号和参数会保留。插入后可用 Ctrl+Z 撤销。该功能只补全约定变量名，不会执行脚本或自动连接设备。

使用前需自行创建实例，例如：

```python
from mobibot import AdbClient, AutomationSession, Phone

phone = Phone(AdbClient(), "设备序列号")
automation = AutomationSession(phone)
```
