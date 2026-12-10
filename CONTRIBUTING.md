# 贡献指南

感谢你对 ZLL 项目的兴趣！我们欢迎各种形式的贡献。

## 开发环境设置

```bash
git clone https://github.com/bigzhu/zll.git
cd zll
poetry install
```

## 日常检查命令

```bash
# 代码检查与格式化（统一使用 Ruff）
poetry run ruff check zll tests
poetry run ruff format zll tests

# 类型检查
poetry run mypy zll

# 运行测试与覆盖率
poetry run pytest
poetry run pytest --cov=zll --cov-report=term-missing
```

## 提交规范

使用清晰的常规提交前缀：
- `feat:` - 新功能
- `fix:` - 修复 bug
- `docs:` - 文档更新
- `test:` - 测试相关
- `refactor:` - 代码重构
- `chore:` - 构建过程或辅助工具变动

提交前请确保 `ruff check`、`ruff format --check`、`mypy` 与 `pytest` 全部通过。
