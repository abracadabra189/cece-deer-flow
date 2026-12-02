# scripts/

本技能的取数与生成逻辑由模型按 `references/` 中的规则执行，无需独立脚本：

- **取数**：只调用 `cece-hydc-data` 的 `hydc.mjs`（见 `references/hydc-command-map.md`）
- **断点续跑**：模型按"分片落盘 + progress.json 进度文件"规则执行（见 SKILL.md），中间产物写工作目录文件
- **分析与生成**：按 `references/生成规则.md` 的框架由模型生成

本目录预留，供后续需要脚本化的环节（如大批量分片取数的辅助脚本）使用。
