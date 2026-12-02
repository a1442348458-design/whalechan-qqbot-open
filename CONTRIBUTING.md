# 参与贡献

欢迎提交代码、文档、Bug 反馈和功能建议。源码同时托管在 [Gitee](https://gitee.com/asdnasda/whalechan-qqbot-open) 和 [GitHub](https://github.com/a1442348458-design/whalechan-qqbot-open)，两边内容一致，任选一处提交即可。

## 反馈问题

- Bug 与功能建议：[GitHub Issues](https://github.com/a1442348458-design/whalechan-qqbot-open/issues) · [Gitee Issues](https://gitee.com/asdnasda/whalechan-qqbot-open/issues)
- 涉及密钥、账号或未修复的安全问题，请不要公开提 Issue，先私下联系维护者。

## 开发环境

后端与管理后台各自的启动方式见根目录 [README](README.md#本地启动)。提交前至少运行：

```bash
cd backend && ruff check .
cd frontend/web && pnpm lint
```

## 提交 Pull Request

1. Fork 或克隆仓库，从 `main` 拉出功能分支（`feature/xxx`、`fix/xxx`）。
2. 提交信息说明改动目的和影响范围。
3. 改动涉及配置项或部署流程时，同步更新 `docker/.env.example`、`docker/release/README.md` 与根目录 README。
4. 向 `main` 分支发起 PR，说明验证方式。

## 许可证

贡献的代码按项目的 [MIT 协议](LICENSE) 开源。上游 FastapiAdmin 的版权声明保留在 [LICENSE](LICENSE)，第三方资源来源见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
