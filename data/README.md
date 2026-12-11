# 公开数据与可复现处理

本目录保存课堂原型实际使用的公开资料。三项数据来自不同设备或模型，**不代表同一真实工厂，也不拼接成一套多锅炉现场数据**。

| 文件 | 来源性质 | 已处理规模 | 适用范围 |
| --- | --- | --- | --- |
| `processed/boiler_history.json` | 浙江化工厂单台燃煤锅炉真实历史测量 | 86,400 条，5 秒间隔 | 真实历史展示、过程变量预测验证 |
| `processed/steamgen.json` | KU Leuven DaISy 蒸汽发生器仿真基准 | 9,600 条，3 秒间隔 | 输入输出动态辨识；不是可响应新动作的现成仿真器 |
| `processed/demand_history.json` | SustainGym 热电联产工艺蒸汽目标序列 | 25,958 条，通常 15 分钟间隔，12 个连续段 | 蒸汽目标需求预测；不是已证实的末端实测消费 |

原始资料的下载链接、许可、字节数和 SHA256 位于 `../sources/public_data_manifest.json`。GitHub 版本的 DaISy 原始数据和处理结果通过 `scripts/prepare_public_data.py --restore` 在本机恢复。处理脚本只使用 Python 标准库，不执行下载的 Python、pickle、ONNX 或 Excel 公式。

## 执行

从项目根目录运行：

```powershell
python scripts/prepare_public_data.py
python scripts/prepare_public_data.py --offline
python scripts/prepare_public_data.py --verify-only
```

第一次执行下载并检查原件。后续默认复用原件，验证已有哈希，不覆盖原件。`--offline` 从本地原件重建；`--verify-only` 只核验所有原始及处理文件的哈希、大小、来源标识和行数。处理 JSON 已通过离线重建得到相同 SHA256 的复现检查。

## 数据约定

每个处理文件结构为 `{ "metadata": {...}, "rows": [...] }`。`metadata` 包含来源、性质、字段映射、单位、采样周期、质量检查、处理规则及局限。

- 浙江数据：只给论文明确的出口蒸汽温度标注 `degC`。其余未证实的压力、流量等单位为 `null`，不得擅自换算成 MPa、t/h 或百分数。`TE_8303` 是一次风预热器出口风温，不能当给水温度。缺失值保留为 `null`；选定字段中减温水流量有 30 个缺失，其余无缺失。未套用作者插补结果。
- SteamGen：压力为 psi、蒸汽流量为 kg/s、氧量为百分数；燃料与空气为源文件的归一化输入。水位输出和负荷扰动的单位未明确，保留未知。采样时间为仿真经过秒数，不能改成现场采集日历时间。
- Cogen：`steam_klb_h` 对应 `Target Process Steam`，单位 klb/h。原表 25,972 条，去掉 14 条重复时间记录（其中 10 条目标冲突），规则是保留文件中首次出现的记录，然后按时间排序。保留 11 处时间缺口，不插值，产生 12 个 `segment_id`。训练窗口不能跨连续段。清洗后的行数与论文使用的 253 个完整日不是同一筛选口径，元数据保留了两者说明。
- 两个日历时序的原始时区未明确，因此 ISO 字符串没有 `Z` 或虚构偏移。界面应展示“来源时区未知”，不能宣称已经转换 UTC。

## 许可与归属

- 浙江数据：Figshare CC0。仍保留作者、论文与数据 DOI 以便引用。
- DaISy：官方网站要求引用；未确认标准 CC/MIT 许可证，不能宣称无条件可再分发或商业使用。
- SustainGym Cogen：采用 Cogen 独立的 CC BY-NC-SA 4.0 许可，不能仅引用仓库整体的较宽许可。原始许可文本一并保存在 `raw/cogen/LICENSE`。

这些数据证明的是特定来源、条件下的离线建模能力。真实工业节能、实时闭环控制和多锅炉现场效果仍需独立验证。
