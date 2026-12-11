# 参考文献（Articles）

2026-12-03 由 Claude 整理。文件校验值和下载地址见 `articles_manifest.json`。

## 主要参考文献

**Chaveliparambil Jayan, Y., Malykhina, G., & Arseniev, D. (2026). A Data-Driven Framework for Dynamic Modeling and Predictive Control of Industrial Steam Boilers Using Neural Networks and LSTM Forecasting. *Applied Sciences*, 16(18), 9304. DOI 10.3390/app16189304**（CC BY 4.0）

和平台的对应：ANN 学锅炉非线性特性 ↔ 平台 ANN 预测；LSTM 预测蒸汽需求 ↔ 需求预测；MPC ↔ 简化 MPC；效率与产汽量的帕累托优化 ↔ 多目标优化。论文结果：效率提高 3%，燃料减少 4%（作者数据）。区别：论文是单台锅炉，平台做多台锅炉的负荷分配和启停。

**PDF 尚未下载**：MDPI 拒绝自动访问。请在自己的浏览器打开 https://www.mdpi.com/2076-3417/16/18/9304 下载，放到本文件夹，文件名 `Chaveliparambil_Jayan_2026_DataDriven_Steam_Boiler_ANN_LSTM_MPC_AppliedSciences.pdf`。

## 辅助参考文献（已下载）

- Er, Wan Alwi, Manan (2023), Load Optimisation of Multiple Boiler System via P-graph, CET 103:175-180, DOI 10.3303/CET23103030 —— 多锅炉负荷分配
- Hu et al. (2025), A long-tailed distribution time-series dataset in boiler equipment, Scientific Data, DOI 10.1038/s41597-025-05096-4 —— 平台浙江锅炉数据的出处
- Ding & Shi (2019), Real-Time Boiler Control Optimization with Machine Learning, arXiv:1903.04958（预印本）
- Somvársky & Havlena (2002), Economic Load Allocation, IFAC World Congress —— 多锅炉经济分配的经典方法

## 未下载（付费或教材）

- Saloux, Runge, Zhang (2023), Energy 285:129524, DOI 10.1016/j.energy.2023.129524 —— 多锅炉 + 机器学习负荷预测 + MPC，有现场验证
- Zhou, Cen, Mao (2001), Fuel —— ANN + 遗传算法低 NOx 燃烧优化（卷号未核对）
- Zhou, Cen, Fan (2004), Energy 29(1):167-183
- Rawlings, Mayne, Diehl, Model Predictive Control（教材）
