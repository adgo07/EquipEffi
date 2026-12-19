# 本轮关键资源基线

## 2026-12-19 主映射链接和校勘

与 `3751db75` 比较，按原始文件字节计算 SHA-256。三份电机 `STANDARD_MAPPING.md.snapshot` 各自与左侧原件逐字节一致，构建仍使用原批准哈希（GB 30253 沿用 LF 归一）。下列新哈希仅用于现行阅读版。原表、Canonical、Golden、冻结变压器资产、模板及派生包均未改动。[收口记录](STANDARD_CLOSEOUT_20261219.md)

| 标准目录 | 修复目标数 | 原主映射 | 现主映射 |
|---|---:|---|---|
| gb18613_2020 | 9 | `cc566c039d582c48ad0601e76db537b1dbbf2a006e16118eae86f97d88891d61` | `73fea4bb5160b6d3ea6e7a19ec0348a32944688e0af5bab47a41b6e9228d3b30` |
| gb19153_2019 | 14 | `56d917c672a371cbc058e912e9a7dac767cfc0ab998c6fa7efe843f4a06f72d6` | `c281a3e9e9d19fd83a00fd901198980d9aa12c9099f5b3d78eed4cd51ddc5cef` |
| gb19576_2019 | 10 | `3fc27f8a84b0504319a2d0bd8f253b7a854a3d4654eab3b45cf0a4416cc144f2` | `43908ad9aa008f3706ea0507c95cbc355b659ae0809648e946a78ca622ea93db` |
| gb19577_2024 | 8 | `f14a3bd8525e229fc6f31129d47d96a8c355485fd629a8ae446a2cf1d431966e` | `6babfb3a11f6ddd6880f14b07d7961a2c213d076e1a71fe4668831676478d94c` |
| gb19761_2020 | 9 | `f034ef545fc390c3c12ba6f85ae8677c460b3f9df0399df516dfcaa5ac508c6a` | `1b9b073217762dbbf23e78cc34b3d3295f68f50792c8738518dd8b8e5fa3ddb6` |
| gb21454_2021 | 7 | `d133ec5e8038d5d9af1ed09d8c68cc2e0e3f2a01d330f96b66e531c3b8ba2fd0` | `0d7651f053e25bc992cfa3cff314b37132c1ca395dd9afc79f8c2de4e125385e` |
| gb24500_2020 | 8 | `dbbc9368c073d4d07fd69aa91851b90d43a9b0fa2c23285c1a6d430be9becb85` | `65c93516c808b706e4e4ce6de4ebc72db7b28e971bca46489521009ab2716c8a` |
| gb28381_2012 | 6 | `e13e1d823511c18c1bfa6f224eee944a18f144972c1b46f074911d6b63aba494` | `1698a14b87b7e8d282365902dcb539793b659f6750aab298a14f15929bd2bb50` |
| gb28381_2026 | 9 | `7d2828f70afa580a6cb637f5363ce94835058cc7e9d4ab9a6a3400e2a7215164` | `1ce06c8d72905bdb00e5d95abd1d4d9097f14dd6a759b92ea5628211f133d3ef` |
| gb29541_2013 | 12 | `210892f704d3e404d84356dcb6448a739859c9f40df549fcd368129728261152` | `fc8b3dd24671ba16caad3455001ead2b8b3fb9a1e7de640cd5b290e6d96a9ada` |
| gb30253_2024 | 11 | `d797d18468ceee999690f9a305ceec5926a81941362f980fa3d844a736ffc19a` | `f8cd28684b6bfbc0e3a6a92f7b81ce46f8f58210db8ccf1a0a14280e564b44df` |
| gb30254_2024 | 11 | `6d208c61176461f32a5076dbf8d367b1afd0efab315bf1aad8a8e48e6e5819ba` | `ebada4a1276a0cb059a0bf70ffd9d859307223e2aa0bf04b091e2a00638d5537` |
| gb32030_2022 | 10 | `339e1a14c778fafce2d95ce1c34b8a4aeee9f8857c4f2c1546228abb837194f9` | `ebb422dfadb0b5144d5ea590d36164ee7f74be99aebca2aa5d3383085ae570dc` |
| gb37479_2019 | 9 | `997561ebf8113e265d8cf21a437b9b980bc22cc307b08d0739c260c20f41a336` | `daaf42f566dd75f610bf45a10603dfc496fa39bf4d89bcf3bd27419ae611fedd` |
| gbt36561_2018 | 12 | `e142534012fea8aedae2417f3b33b70e4faea00bdbd199ac8baea23d2c09bba5` | `0be504f6f68a73d257c9c6b53b789cd4fcc79d94929a27086cb4af72834fa9ba` |

## 2026-12-19 项目复核

以 `3751db757dbbfdcd32fbd7f90c538f1422c53dc9` 为基线。V6.9 模板 SHA-256 为 `6269601a538bf468cadb326b199f7412cc9a028cdb5bec96bcf06bf7c10823f3`，V6.10 为 `98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466`，均与基线 Git 文件逐字节一致。

新标准用的 `_STANDARD_MAPPING_TEMPLATE.md` 仅修正 AGENTS 链接。SHA-256 从 `f44652c3fc621c8f6358bcb0ddaccae03445a05f53a6ecb1c0089beae84a5830` 变为 `8f712393325808081bdf3e243566bb8c400d01b4f955b4229c4fd5864a10b112`。已有标准映射、变压器冻结两件套、Canonical、Golden、计算器版本和数据库迁移未改。

## 2026-12-15 桌面与批量复核

对比 `14cae581`，内置 V6.9 和 V6.10 模板 SHA-256 已复核，与下表一致。电动机标题、扩展设备评价说明列样式与填写提示仅在下载副本中生成。标准原件、Canonical、Approved Golden 和数据库迁移未改。

## 2026-12-12 锅炉补充映射

GB 24500 的 STANDARD_MAPPING.md 增补 EQP-STD-GB24500-001 两项决定。按 Git 文件内容计算，SHA-256 从 `bde66c738dc67a4ed84ea9d0060764fbaff5ba11791d6469c336f71a981513cd` 变为 `dbbc9368c073d4d07fd69aa91851b90d43a9b0fa2c23285c1a6d430be9becb85`。原标准、四表和下列两份模板哈希不变。V6.10 导出时生成带 organic.v1 标识的副本，未覆盖原件。

## 2026-12-12 批量读取复核

对比 `ec0d2d5d`，仅修正带注音文本的读取，模板资源字节不变。以下为修改前后相同的 SHA-256。

| 内置模板 | SHA-256 |
|---|---|
| V6.10 | `98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466` |
| V6.9 | `6269601a538bf468cadb326b199f7412cc9a028cdb5bec96bcf06bf7c10823f3` |

## 2026-12-06 仓库结构整理

离心泵评价器改为直接调用原共享逻辑，来源清单移除退役的通用评价器门面。批量模板的字段与单位校验改用实际批量请求映射和单台请求字段，界面与工作簿校验均复用评价器的吸入方式选项。按清单顺序和规范化 LF 字节复算，已保存记录继续读取原快照与原指纹。

| 来源 | 基线 SHA-256 | 整理后 SHA-256 |
|---|---|---|
| 离心泵计算器来源 | `5b5218ca69bc71522f63260d353aeac0b74edaf7e5037c22950b74613423b4c2` | `3a2d692dd043a11e2de998d1a4578eb482f299112537dcb6929652e8095eaf2f` |
| `extended_rule_fingerprints.json`（LF） | `203d0cf107711d2e9b78c9a3a23444be70faf5c8376ef838b8794a5450ad345e` | `d331c51efc86da83837c515e4b76e5f00ecfc887b2520236c3a5b8d2d9cd3b45` |

暖通五项标准因共用数值模块移除无调用的双线性插值函数而重算源码指纹，各自规则版本与标准表值沿用基线。对照 `22d902e`，正式 Application 评价了相同的 1,000 条合成离心泵输入，覆盖十个类别选项，逐条快照在排除评价时间与源码指纹后摘要一致，SHA-256 为 `e2a77b0a638fb5f4beacc0bc7ecc9ef495eb95fa8523f24561f0d2aafefa5327`。

## 2026-12-06 软件内说明复核

填报版 6 使用布局标记 `v6.10-guided.v6`，继续读取填报版 1–5。模板清单按 Git LF 字节核对，SHA-256 从 `bd0ab8b11a1032e99f8d1dd28e6f667d7206b381ed8452b3b9ad4f9a52df9191` 更新至 `4f45ce7f648da6db3586a60d83b26cbe1c9e1ef9d952ba9c4f52bc3f0a8eb81a`。V6.10 内置工作簿的 SHA-256 为 `98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466`。

暖通页面复用额定工况的字段对应关系。五项标准的实现指纹随共用模块更新，清单 LF SHA-256 由 `6d3129c1430b255f92d788702663aecb71640d94d8aee18f2ea88f7fad0c6cfd` 变为 `203d0cf107711d2e9b78c9a3a23444be70faf5c8376ef838b8794a5450ad345e`。计算分支及标准表值沿用基线。

离心泵评价服务统一了「不确定类别」的结论显示。按既有源码清单及 LF 字节重算实现指纹，从 `8c3ed4f06069320bb87d7275b870c4b8a8d3b2f2c8a7cafc3d7f0b048af33ac3` 更新至 `5b5218ca69bc71522f63260d353aeac0b74edaf7e5037c22950b74613423b4c2`。历史记录保留评价时的指纹。

## 2026-12-06 批量评价交付复核

填报版 5 的模板清单按 Git LF 字节核对，SHA-256 从 `8ca9d127adc7f04f787df0dfaa22f94b59faba186c00d3313b8cf91267290f75` 更新至 `bd0ab8b11a1032e99f8d1dd28e6f667d7206b381ed8452b3b9ad4f9a52df9191`。V6.10 内置工作簿仍为 `98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466`。

九项扩展标准共享的输入校验服务新增了字段级错误详情。按仓内生成器重建 `extended_rule_fingerprints.json`，SHA-256 由 `d4082272f6f0778a4add4a20f2732a1d16a820c57bb75677eacc4b78d4e88eee` 更新至 `6d3129c1430b255f92d788702663aecb71640d94d8aee18f2ea88f7fad0c6cfd`。九项标准各自的规则版本、判级规则和标准表值沿用原基线。

## 2026-12-04 风管机组与热泵热水机比较值追溯

GB 37479 与 GB 29541 的资料直填指标在单台和批量快照中补存实际比较值。按现有 LF 来源清单计算，`extended_rule_fingerprints.json` 的 SHA-256 从基线 `909771ff49a260b31ba81f6e1cdb8b375f16992369c06c39968fabef8348ff54` 更新至 `d4082272f6f0778a4add4a20f2732a1d16a820c57bb75677eacc4b78d4e88eee`。共用暖通计算文件的五项实现指纹同步，独立规则版本和标准表值沿用。

## 2026-12-04 标准入口一致性

锅炉限定值结论扩充了共享枚举，兼容评价入口也调整了共享取值逻辑。按既有源码清单及 LF 字节重算离心泵实现指纹，由 `08cc28eaedd71159cd72a4d1f987323d175177a502927937105fc6bc0cb31613` 更新至 `8c3ed4f06069320bb87d7275b870c4b8a8d3b2f2c8a7cafc3d7f0b048af33ac3`。既有历史记录保存当时的指纹。

## 2026-12-02 工厂试用修复

模板清单按 Git LF 字节核对，由 `2dae1f3eb0fb871b232555f0bcf27d05809eb9a311b34e334e106e73cf59c2e1` 更新至 `8ca9d127adc7f04f787df0dfaa22f94b59faba186c00d3313b8cf91267290f75`。内置 V6.10 工作簿仍为 `98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466`。填报版布局修订号为 `v6.10-guided.v4`。既有 v3 下载件读取复验证据见 QA-FACTORY-20261202。

离心泵评价请求新增选填安装位置，按既有来源清单计算的实现指纹由 `d3ee24a9ccc5c031f9f2faabc7bad092a5f171689ff9a73c4a1ad840c0e441cf` 更新至 `08cc28eaedd71159cd72a4d1f987323d175177a502927937105fc6bc0cb31613`。

九项扩展标准的目录元数据与评价入口位于同一来源文件。按既有来源清单重建 `extended_rule_fingerprints.json`，LF SHA-256 由 `3fe02371b41f7ddce362706e49e2424c4c477e47f8415757f3cfa064a592b857` 变为 `909771ff49a260b31ba81f6e1cdb8b375f16992369c06c39968fabef8348ff54`。各标准的 rule_version 与表值沿用原基线。

## 2026-12-02 查表追溯数据 ID 收集逻辑合并

相对 `422ce8ad`，离心泵计算器复用同一函数收集嵌套查表的数据 ID，保留首次出现顺序。按既有源码清单计算的 SHA-256 从 `4c7679c0c6021c0464bf902c3e1d66fead2baae0254559d8b41a9c4bc2ced316` 更新为 `d3ee24a9ccc5c031f9f2faabc7bad092a5f171689ff9a73c4a1ad840c0e441cf`。

## 2026-12-02 非有限数校验及扩展设备记录保存

基线为 `510153fa`。两个指纹按现有来源清单重新计算。有限数的数值规则和标准表值继续沿用。

|来源|原 SHA-256|修复后 SHA-256|
|---|---|---|
|离心泵计算器来源|0b21da3f2bc8c9458d153e21ab390d6efc6c333c6ede302722749a0e12dd12fe|4c7679c0c6021c0464bf902c3e1d66fead2baae0254559d8b41a9c4bc2ced316|
|extended_rule_fingerprints.json|7e2e9bdc59fdc61e7cde85a97e486c76b630b89c2a420975a620b68f6f1ab0cb|3fe02371b41f7ddce362706e49e2424c4c477e47f8415757f3cfa064a592b857|

## 通风机与鼓风机基础量计算

|资源（Git LF 字节）|22fa148a|本次|
|---|---|---|
|TEMPLATE_MANIFEST.json|733f3e10800c18581a9d74a68e59c3c4814e831286443a14f34430b2df7217c8|2dae1f3eb0fb871b232555f0bcf27d05809eb9a311b34e334e106e73cf59c2e1|
|extended_rule_fingerprints.json|467d97bd2f678642510715f443d43626047f586c39b9d7775ba9b4f040f20682|7e2e9bdc59fdc61e7cde85a97e486c76b630b89c2a420975a620b68f6f1ab0cb|

## 2026-12-01 GB 32030 五族案例及查表条件 v10

源基线 `c67a58f`。扩展算法清单 `extended_rule_fingerprints.json` 的 SHA-256 由 `0b15c153f264b379d0df9f9d19ed0ed47deea4147e13a6db4a08f2bcb51214d9` 更新为 `467d97bd2f678642510715f443d43626047f586c39b9d7775ba9b4f040f20682`。本轮使用的产品标准原表、附录曲线与 V6.10 模板沿用既有资源。共用模块的代码指纹随源码重建，业务规则版本仅 GB 32030 更新。

## 2026-12-01 GB 32030 型号与规定点校验 v9

相对 `eeec4ff`，两处计算入口的校验顺序有变。算法清单 `extended_rule_fingerprints.json` 的 SHA-256 从 `324069049a4061be0939e4d79b4cc21f0926d23c6499c4c8c980f0bba5a2de8d` 更新为 `0b15c153f264b379d0df9f9d19ed0ed47deea4147e13a6db4a08f2bcb51214d9`。标准表、曲线及模板资源沿用下列 v8 基线。

## 2026-12-01 GB 32030 五族核算规则 v8

源提交 `51772948`。涉及核算的资源及模板清单按 Git LF 字节记录；内置 V6.10 工作簿原件沿用既有哈希。

|文件|SHA-256|
|---|---|
|gbt2816_2014_annex_a_curves.json|`b11c01656b91043233937fa8c93e84595db5027637e7fd566bcf6a940affdeb1`|
|gbt2818_2014_motor_guarantees.json|`3e9d5b6f1d3dea219a2c8567b1bfa62839b26422e0d7402c9d5fa9aff0e09985`|
|gbt24674_2021_sewage_pump_points.json|`fe74141b48dce0fcced1bc33001470a99d298b512e90a4dd79fe0fd34d21e872`|
|gbt25409_2025_small_pump_annex_a.json|`8c82f25442b4ef853546a8c0bfc85dd9db0b9d799f73a80c6c037e9cb245d141`|
|jbt10608_2017_motor_guarantees.json|`1b0959ca30de4793204e2b333f2a4f7f0afa4854982dd19150cacc07bf3dacb0`|
|jbt10608_2017_annex_curves.json|`d6f310813c037484a1aa02255b012c626a7c716dfc77021a5e846ae32c5ae53a`|
|jbt11916_2025_motor_guarantees.json|`083d00d249a522e8956862e271ca4853d8ae253de0be1057cc64459d4d74efbb`|
|jbt11916_2025_axial_mixed_annex.json|`df2404f3d1109dbb63d98026479e61c5fef740eeb6765a0d2d5de6382ee333f7`|
|jbt11916_2025_annex_curves.json|`ac93a6b463577096d8358ecbbee8b55a79df7f3031f1352bad389aa91d28c267`|
|extended_rule_fingerprints.json|`324069049a4061be0939e4d79b4cc21f0926d23c6499c4c8c980f0bba5a2de8d`|
|TEMPLATE_MANIFEST.json|`733f3e10800c18581a9d74a68e59c3c4814e831286443a14f34430b2df7217c8`|

## GB 32030 小型潜水电泵半内装修正

源基线为 `51772948`，GB 32030 规则版本更新为 `gb32030-2022.v7`。扩展规则清单 `extended_rule_fingerprints.json` 的 SHA-256 从 `83012b03224468ba5dc70c22b5f63697a6ed1bfd7f93348fea06f8cd33648f99` 更新为 `1084dbc089ba4d646c4ae3da032baaeb2c74b94ce21ab3919c30a4b05c915510`。产品标准 PDF、转录原表、附录资源和工作簿模板沿用已登记的文件指纹。

## 2026-12-01 候选交付复核

扩展算法清单为每项标准单列 `rule_version`，共用实现的 SHA-256 单独记录。此次清单从 `6b71cd8ea6eda0cf250b9bc995524fd6feb76587529339a208983b119eb76afc` 更新为 `83012b03224468ba5dc70c22b5f63697a6ed1bfd7f93348fea06f8cd33648f99`。

模板清单 `TEMPLATE_MANIFEST.json` 按 Git LF 字节核对，SHA-256 从 `06ce8112b89ac37965ebefa208de8c8e9f65ace7e73e83444b82fb1447aff722` 更新为 `5b1ea08535029a3a3176b85239f586be9ddb11c75f01a0f7db8e1f3c54130ad2`。V6.10 内置原件仍为 `98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466`。派生下载布局 `v6.10-guided.v1` 与实际输入文件的哈希一并进入批次快照。

## 铭牌与可选换算入口复核

基线 `93d5c65`，规则指纹文件 `extended_rule_fingerprints.json` 的 SHA-256 从 `70b784d085d886230968ffd3f86b30244f0147962375a6ec69b53e9e5a5341f6` 更新到 `6b71cd8ea6eda0cf250b9bc995524fd6feb76587529339a208983b119eb76afc`。三类电机的版本及换算适用范围见[机电复核](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/basic_parameter_review/electromechanical.md)。

## 其余12项标准的基础输入复核

以 `de9461c` 为基线。鼓风机与五项暖通补入基础量换算后，`extended_rule_fingerprints.json` 的 SHA-256 从 `ed122c08a9ad428ca0ccb3c5d1daca146530206b0b743fa8ba5848e35a92ef48` 更新为 `70b784d085d886230968ffd3f86b30244f0147962375a6ec69b53e9e5a5341f6`。锅炉计算器用 `gb24500-boiler-v1.2.0-candidate` 标识按唯一类别取燃料的入口。[范围与依据](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/basic_parameter_review/README.md)

## 基础参数推导规则指纹

相对于 `b91a439`，GB 19761、GB 32030、GB/T 36561 计算器版本分别更新为 v4、v6、chapter7.v4。扩展规则清单 `extended_rule_fingerprints.json` 的 SHA-256 从 `75ecc98c18f45e771006d9f93993df80fa16a22bd1f8eeed5891427968f2f931` 更新为 `ed122c08a9ad428ca0ccb3c5d1daca146530206b0b743fa8ba5848e35a92ef48`。清单对风机额外记录 `fan_parameters.py`，可以离线复核。V6.10 内置原始模板继续保留，下载时按当前字段契约生成填报副本。

## 六标准 Stage D 规则资源

以下为 Git 中实际交付的 LF 内容 SHA-256。历史记录仍保留保存时的规则身份。

|文件|c7dfe3a|ceecb49|
|---|---|---|
|extended_rule_fingerprints.json|`187ddd5bf4ea5a787eb6a02641d98a5221c2ccf64f2234507a6ddff7c55128ff`|`75ecc98c18f45e771006d9f93993df80fa16a22bd1f8eeed5891427968f2f931`|
|grading_decisions_air_water.json|`bca850e78d9ca05155cf8bcf5d05aa870136798674b791dbf68dea9d14bfa7e7`|`d01aaa28e1bc7c9c23119f96236a980866a7b90ace7e6214b59e018cafff56a8`|
|grading_decisions_climate.json|`3056ac5a60ddf2cca2d1fd9b757bc34794cc05d04e2f0572130afb76f86e7563`|`1257be76a138b77c502e1fcf9b26503df623ccbda4ee6de169c215b32b229fb7`|
|grading_decisions_furnace.json|`d8ee2139812a98db00b9424f858bfd2d07ee1b8b2c06c4f41eb89b3ffd85d68c`|`88f43d26f742f69f0e8fee15c1f139815d799a94ed36fbaad45f23acafd9498a`|

## PR #52 后批准的分歧判据

[D01～D19 实施与验收](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/GRADING_DECISIONS_IMPLEMENTATION_AFTER_52.md)。校验使用 SHA-256。

|资源|改前|本轮|
|---|---|---|
|extended_rule_fingerprints.json|8f0eaf83c7622f67e086291ef61d001e20f1fe8200bafd3c43b09f32accf8997|`187ddd5bf4ea5a787eb6a02641d98a5221c2ccf64f2234507a6ddff7c55128ff`|
|grading_decisions_air_water.json|新增|`bca850e78d9ca05155cf8bcf5d05aa870136798674b791dbf68dea9d14bfa7e7`|
|grading_decisions_climate.json|新增|`344f6a8135984630bdf11cbbf02cc854d2f8c5af064a274a94dbd2a89addf059`|
|grading_decisions_furnace.json|新增|`d8ee2139812a98db00b9424f858bfd2d07ee1b8b2c06c4f41eb89b3ffd85d68c`|

2026-11-17锅炉Stage C；基于ff071674e8529b85e79a524d6816f024d27265cd，以下只登记本任务关键资源。原模板、源表、主映射、变压器冻结资产、Approved Golden及锁不覆盖。

|资源|修改前SHA256|当前SHA256|
|---|---|---|
|`src/equipeffi/resources/TEMPLATE_MANIFEST.json`|`f2053e4fee9a647542565beef9303fd6b925ad584fab2c7d2cc2e3c36d497c7f`|`fbce41bc60c93376d32a1a0beb07c38eee854be83aea3235ea71f7564250dad4`|
|`src/equipeffi/resources/standards/gb24500_2020_candidate.json`|`新增派生资产`|`696c469873cca486b185422cc3dde60d2fa5663b5ec3080e73a04015e04debf5`|
|`src/equipeffi/resources/templates/设备能效分析空白模板_重构版V6_7.xlsx`|`新增派生资产`|`ebaef4e0e7fd87f65127549b39eff2e446990f76d5cb79f6e0af06d9d552aabf`|
|`docs/standards/gb24500_2020/data/GB24500_2020_TABLE_VALUES.xlsx`|`9f8e243b96ea45cd0c1f1a33dc1c0a7b62eaa8a5f2f9095234c427463a68de1a`|`9f8e243b96ea45cd0c1f1a33dc1c0a7b62eaa8a5f2f9095234c427463a68de1a`|
|`docs/standards/gb24500_2020/STANDARD_MAPPING.md`|`454d1547e21b9e959c1b43116820950adfa6e082dca1222e5092f11f3777bdee`|`454d1547e21b9e959c1b43116820950adfa6e082dca1222e5092f11f3777bdee`|
|`platform-lock.json`|`87a8786f9d630609204b240a496f92bdcbc75904ffc2db71f6f318b596e2c3f4`|`b45cb389605c367f8f6bde528da4d01616a1e5151b6631f13bd1440882175d53`|
|`src/equipeffi/resources/standards/gb20052_2024_v21.json`|`04bba0c1b8e2bf00ff7c3a4b92cfacc7607939548deedfe768b5046289026a8f`|`04bba0c1b8e2bf00ff7c3a4b92cfacc7607939548deedfe768b5046289026a8f`|

## 2026-11-25 通风机、鼓风机和潜水电泵候选派生资产（LF）

|资源|修改前SHA256|当前SHA256|
|---|---|---|
|`src/equipeffi/resources/standards/air_water_candidate.json`|新增派生资产|`daa168648d5c5e45bd4474d0b4af0ab4a95291160605d79ac5f0aaa942ec3c04`|

## 2026-11-25 全设备审看候选

|资产|交付 SHA256|
|---|---|
|设备能效分析空白模板_重构版V6_8.xlsx|`a0092102d91df6b4af6a24636001c84a9dd8c7e058742103ed883802eeead91f`|
|air_water_candidate.json|`daa168648d5c5e45bd4474d0b4af0ab4a95291160605d79ac5f0aaa942ec3c04`|
|climate_candidate.json|`4aa9254f681a38ac1ef647bc627cc20561a08e0bca7e50acca00f8fc54b7cfb4`|
|gbt36561_2018_chapter7.json|`4e0580cee726a7ab4719bfe303233013dc074709e5b0e258fdfc85acd9562f56`|

## 2026-11-25 V6.9全设备测试候选

功能与模板基线为 `73825031521eae86784ae0e55364c34c0810b04b`。下表为实际运行资源字节的SHA-256，小型附录A与小型表内点分别校验。

|资产|SHA-256|
|---|---|
|设备能效分析空白模板_重构版V6_9.xlsx|`6269601a538bf468cadb326b199f7412cc9a028cdb5bec96bcf06bf7c10823f3`|
|jbt10608_2017_guarantee_points.json|`c650359767c1eb9355f1390af2881ac909d15c36c53382d72b125e1aaba4f6fd`|
|gbt2816_2014_well_pump_points.json|`6c10aa700d6c27a9673a19be85d5abb92e3db5fe95df16b9a20aa2a1106b7d6c`|
|jbt11916_2025_centrifugal_basis.json|`681d2c06aa7a5593ba5bbb9c9200048c20ee0c0e2de4c3b6ecd15c068605ad37`|
|gbt24674_2021_sewage_pump_points.json|`8caf1ccebd830f811f6a0a7da263a914661346deb0d5d453f4993a62f77b5122`|
|gbt25409_2025_small_pump_points.json|`b5ef3fb4e1309cfbe6a7c77f6de60bfdc16603bffc0a996aa000f7b4e1adebf6`|
|gbt25409_2025_small_pump_annex_a.json|`3dfcfc7253412b4a5d062696924fb529441e5a785341234ce341f772d5b3520a`|
|extended_rule_fingerprints.json|`8858e24f7bebcb68c2c03989c46bc3d65bb35d5d51d2f13bcc0cbad7d019b9fe`|

Owner 后续确认 GB 19577 各通道先核全部三级底线再自动择优，GB 21454 表1小容量单冷采用双指标较低等级。最新统一模板为 V6.10，人工复验共70行。见[固定版本验证与包身份](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/ALL_STANDARDS_V69_VALIDATION_20261125.md)。

V6.10 候选 `c127ea0` 的 `设备能效分析空白模板_重构版V6_10.xlsx` SHA-256 为 `98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466`。

V6.10 候选 `c127ea0` 的 `extended_rule_fingerprints.json` SHA-256 为 `5611932122d1bfe435ccc8f46862a140b29e480ee80a13090ecd82cee98bc410`。

## 2026-11-28 全设备独立装配整合

保留 V6.10 模板及原始运行表格文件。共享暖通、风机及潜水泵数据新增分区校验，随整合源码重新生成 `src/equipeffi/resources/standards/extended_rule_fingerprints.json`，SHA-256 为 `483de0bef2889b5bc9fb4e681a2d11bb459f36f97d7fd70daf517d3eb92f30aa`。

## 2026-11-29 额定指标和工作制提示

计算代码变动产生新的扩展规则指纹。下表文本文件哈希按 Git LF 内容核对。空白 V6.10 下载时只替换填写说明和保留列表头，内置模板沿用既有字节。高压电机 A.3 映射与六表工作簿继续用原哈希校验。

|资源|原 SHA-256|现 SHA-256|
|---|---|---|
|src/equipeffi/resources/standards/extended_rule_fingerprints.json|483de0bef2889b5bc9fb4e681a2d11bb459f36f97d7fd70daf517d3eb92f30aa|360ef6f2322a338688570a04045306384b85de990880069713340738e53d6147|
|src/equipeffi/resources/TEMPLATE_MANIFEST.json|06ce8112b89ac37965ebefa208de8c8e9f65ace7e73e83444b82fb1447aff722|06ce8112b89ac37965ebefa208de8c8e9f65ace7e73e83444b82fb1447aff722|
|docs/standards/gb30254_2024/STANDARD_MAPPING.md|6d208c61176461f32a5076dbf8d367b1afd0efab315bf1aad8a8e48e6e5819ba|6d208c61176461f32a5076dbf8d367b1afd0efab315bf1aad8a8e48e6e5819ba|
|docs/standards/gb30254_2024/data/GB30254_2024_标准表值.xlsx|b3755111a4f20a7f4cf1a6e37e48a4e17d4e0dcb8cea2ab88211fc67cf822912|b3755111a4f20a7f4cf1a6e37e48a4e17d4e0dcb8cea2ab88211fc67cf822912|

内置 V6.10 工作簿 SHA-256 为 `98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466`，本轮实测下载副本为 `2ca17c8c53bd7ec0c1205b1975fdb2232b3afd21e93ff2e4a105aa3045fa76a4`。

## 2026-11-29 输入规范和提示

|资源|此前 SHA-256|本轮 SHA-256|
|---|---|---|
|内置 V6.10 源模板|98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466|98252de82c1f86bc6ef7f8dc26555e8f206cddab1095a663348182cd356e9466|
|实测下载副本（具体工作簿）|2ca17c8c53bd7ec0c1205b1975fdb2232b3afd21e93ff2e4a105aa3045fa76a4|6f7be42ebb31f97dfadb144545c700dcce219ec6025321599ef3456a6052f0b3|
|extended_rule_fingerprints.json|360ef6f2322a338688570a04045306384b85de990880069713340738e53d6147|8f0eaf83c7622f67e086291ef61d001e20f1fe8200bafd3c43b09f32accf8997|

离心泵计算器来源指纹由 `3e551171118361c65c9fabe23a44569652f898cd74b695bc360d511e3cb2f074` 更新为 `0b21da3f2bc8c9458d153e21ab390d6efc6c333c6ede302722749a0e12dd12fe`。单独从最终 EXE 读取的运行指纹与源码派生值一致。
