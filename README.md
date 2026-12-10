# ZLL - SSH Connection Manager

[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

一个轻量高效的 SSH 连接管理工具，帮助你快速管理和连接到远程服务器。

## 特性

- **安全优先**: 仅支持 SSH 密钥认证，不存储密码；使用 `subprocess` 参数列表调用 `ssh`，杜绝 shell 注入
- **命令行直连**: 支持 `zll prod`、`zll 0` 一行直连，也支持交互菜单逐级筛选
- **完整增删改查**: 支持添加、编辑、带确认的安全删除，以及中文等宽对齐表格展示
- **兼容扩展配置**: 向后兼容经典 4 列 CSV，按需支持 `IdentityFile`（`-i` 私钥）与 `ExtraArgs`（如 `-J` 跳板机）
- **一键导入**: 支持从 `~/.ssh/config` 导入已有主机（自动去重）
- **零重依赖**: 仅依赖 `platformdirs` 与 Python 标准库

## 安装

### 使用 pip / pipx 安装

```bash
pipx install zll
# 或
pip install zll
```

### 从源码可编辑安装（推荐日常开发）

```bash
git clone https://github.com/bigzhu/zll.git
cd zll
pipx install -e . --force
```

## 使用方法

### 命令行快捷方式

```bash
zll                       # 启动交互式菜单
zll 0                     # 直接连接序号 0 的主机
zll web                   # 按关键字（大小写不敏感）匹配；唯一命中直连，多条进入筛选菜单
zll -l [keyword]          # 仅列出全部或匹配的主机
zll -a                    # 交互式添加一条连接
zll -e                    # 用 $VISUAL / $EDITOR 打开 hosts.csv
zll --import-ssh [path]   # 从 ~/.ssh/config（或指定路径）导入主机
zll -c /path/hosts.csv    # 指定自定义配置文件（也支持 ZLL_CONFIG 环境变量）
zll --term xterm-256color # 按需覆盖传给 ssh 的 TERM（也支持 ZLL_TERM）
zll -V                    # 查看版本
```

### 交互菜单指令

- **输入序号**: 直接连接当前视图中对应序号的主机
- **输入关键字**: 按主机名、用户名、`user@host` 或备注做大小写不敏感筛选（可逐级叠加）
- **`a`**: 添加新的 SSH 连接
- **`e`**: 编辑当前视图中指定序号的连接（回车保持原值，输入 `-` 清空可选字段）
- **`d`**: 删除当前视图中指定序号的连接（按原始行号精确删除并带二次确认）
- **`r`**: 处于筛选状态时重置为完整列表
- **`q`** / `Ctrl+C` / `Ctrl+D`: 退出程序

## 配置文件

连接信息默认存储在 CSV 文件中（可通过 `-c` 或 `ZLL_CONFIG` 覆盖）：

- **macOS**: `~/Library/Application Support/zll/hosts.csv`
- **Linux**: `~/.local/share/zll/hosts.csv`
- **Windows**: `%LOCALAPPDATA%\bigzhu\zll\hosts.csv`

基础 4 列格式完全兼容：
```csv
User,Host,Port,Description
root,192.168.1.100,22,Web Server
admin,db.example.com,22,Database Server
```

使用私钥或跳板机等扩展字段时自动升级为 6 列格式：
```csv
User,Host,Port,Description,IdentityFile,ExtraArgs
root,10.0.0.10,2222,Prod Bastion,~/.ssh/id_prod,-J ops@jump.example.com
```

## 开发

```bash
poetry install

# 代码检查与格式化
poetry run ruff check zll tests
poetry run ruff format --check zll tests
poetry run mypy zll

# 运行测试与覆盖率
poetry run pytest
poetry run pytest --cov=zll --cov-report=term-missing
```

## 许可证

MIT License - 详见 [LICENSE](LICENSE) 文件。

## 变更日志

### v0.3.0
- 修复关键字搜索对大写字母失效、缺列 `IndexError`、空端口未回退 22、过滤后删除删错行等问题
- 使用 `subprocess.run` 替代 `os.system`，消除命令注入并保留真实退出码与终端 `TERM`
- 去除增删后递归调用 `main()` 与模块导入副作用，补齐 `Ctrl+C`/`EOF` 优雅退出
- 新增 CLI 参数（`zll <query>`、`-l`、`-a`、`-e`、`--import-ssh`、`-c`、`--term`、`-V`）
- 新增交互编辑（`e`）、重置筛选（`r`）、删除二次确认与中文等宽表格对齐
- 引入 `HostEntry` 数据类并支持可选 `IdentityFile` 与 `ExtraArgs` 列，原子写入 CSV
- 用 `platformdirs` + 标准库 `csv` 替换 `appdirs` 与 `zbig`，统一工具链为 `ruff` + `mypy` + `pytest`

### v0.2.0
- 重构代码结构并添加类型注解、文档与开发工具配置

### v0.1.11
- 基础功能实现
