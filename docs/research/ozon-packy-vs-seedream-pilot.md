# packy vs seedream vs qwen 生图对比（同 spec 同品）

2026-11-16，pilot sku 5980454127（衣物挂烫机），**同一份 packy-v1 spec/提示词**，
仅换生图后端（IMAGE_BACKEND=packy|seedream|qwen），各 9 张全成功。
产物：`data/gen/pilot-5980454127/`（packy）、`-seedream/`、`-qwen/`。

## 结论：packy 文字准确度胜出，seedream 重现西里尔字母级错误

| 维度 | packy gpt-image-2 | seedream 5.0 pro |
|---|---|---|
| 西里尔准确度 | 主图 + slot2 全部字母级正确 | 主图卡2「Помещается」尾部字母粘连；slot2「Эрггономичная」（多一个 г，应为 Эргономичная） |
| 字体契约（粗窄无衬线/全大写） | 遵循 | 部分遵循（大小写混排、小字常规字重） |
| 版式/两色系 | 遵循 | 基本遵循（icon 偏白灰） |
| 产品同一性/姿态 | 保持 | 保持 |
| 摄影质感 | 好 | 好（slot2 背景更干净） |
| 单品 9 张耗时 | 12.8 min（~85s/张） | 16.1 min（~107s/张） |
| 单张成本 | ~$0.5（第三方标价，待控制台核实） | 报告占位 $0（方舟按张计费，待控制台核实，通常显著更低） |

## qwen-image-3.0（第三组，IMAGE_BACKEND=qwen）

- 9/9 成功，**4.4 min**（~29s/张，最快），记账 $0.30（旧轨价 0.033/张）；1536x2048 被接受。
- 不带旧轨禁文字 negative_prompt（新逻辑直渲俄语），prompt_extend=False。
- **西里尔字母级错误 4+ 处**：主图卡3「Для шёлка и **шёды**」（应为 шерсти）、
  「без **полраждений**」（应为 повреждений）；slot2 标题「Удобно в **руме**」（应为 руке）、
  「при **истользовании**」（应为 использовании）。
- 版式/两色系偏离模板（主图背景变浅色室内，非主色深蓝色调）；slot2 产品外形轻微漂移。
- 结论：qwen 直渲俄语不可用，除非恢复旧文字双轨制（PIL 贴字）——已退役，不回退。

样本量 n=1/后端，非统计结论；但 seedream 的两处字母错误具体可见，
触发 Ozon「文案错误」毙品死因风险——旧文字双轨制的根因在 seedream 上重现。

## seedream API 契约（已验证可用）

- 端点：.env SEEDREAM_BASE_URL 为完整端点 `https://ark.cn-beijing.volces.com/api/v3/images/generations`。
- JSON body：model=doubao-seedream-5-0-pro-260628、prompt、image（URL 或 base64 Data URI，I2I）、
  size="1536x2048"（显式宽x高，精确 3:4）、response_format=url、output_format=png、
  watermark=false（Ozon 禁水印）、stream=false；n>1 被拒。
- 返回 data[0].url/b64_json，与 packy 同形态；限流 500 张/分钟。
- 提示词建议 ≤300 汉字/600 英文词；主图长 prompt 未报截断但属观察点。

## 决策状态

[user-decided 2026-11-16] seedream 图片质量不达标（西里尔字母错误），换回 packy。
三组对比后 packy 仍是唯一满足「俄语直渲零字母错误」契约的后端。
默认后端 packy（IMAGE_BACKEND 缺省）；seedream/qwen 代码留作可切换开关，seedream 配置键已降为可选。