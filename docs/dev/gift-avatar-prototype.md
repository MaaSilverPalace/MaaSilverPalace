# 赠礼头像候选识别原型

## 本地试用

在包含 Pillow、NumPy 和 OpenCV 的项目环境运行（OpenCV 版本见 `requirements-fast.txt`）。Wiki 素材只保存在本地，**不内置到 MSA**；游戏素材版权属于 HappyElements / 乐元素。

```powershell
.venv\Scripts\python.exe -I -X utf8 tools/collect_gift_avatars.py .local/gift-wiki-avatars
```

采集器从[银城档案室角色索引](https://sp.csxylic.com/characters/)逐页读取实际公布的角色及皮肤，生成 `heads/`、`index.md` 和带源页地址的 `manifest.json`。需要更新时指定新目录，旧索引和图像不会被覆盖。

```powershell
.venv\Scripts\python.exe -I -X utf8 tools/probe_gift_avatars.py .local/gift-wiki-avatars frame.png --layout profile --target 厄什栗
```

`frame.png` 是已经打开列表的安卓 16:9 横屏截图；`profile` 对应侧写的「选择角色」，`identity` 对应身份页的「角色列表」。输出 `candidates` 和可选的 `target_candidate`。`center` 是原截图像素坐标，分数是模板相似度，不是正确率；目标无匹配、两种角色的分数过于接近或目标有多个位置时，不返回可用的目标候选。

## 安卓赠礼接入

源码版自动发现 `.local/gift-wiki-avatars/`；便携版可将 `manifest.json` 和 `heads/` 解压到 `user/gift-avatars/`（如设置了 `MSA_DATA`，相对于其数据目录）。也可用 `MSA_GIFT_AVATARS` 显式指定合集目录。运行时不下载素材；没有合集、没有 OpenCV，或指定的收礼人不在合集时，继续用原有六点取色。PC 和「当前角色」不启用新的候选搜索。

- 只在左侧列表内匹配，排除背景动画；用多尺度头像内部裁切避开边框、选框、角标和等级文字。不同皮肤以 Wiki 角色 ID 合并，不把皮肤名当角色名。
- 安卓两种列表用实测行距估计当前行偏移，不固定行坐标。每次停稳后重新匹配；如当前屏没有目标，先向下再向上搜索，每方向最多六次，画面不再移动则停止该方向。
- 头像仅用于选择候选。身份页还是要核对标题和角色名，侧写列表也要核对选框和游戏显示的姓名。赠礼确认、名额和扣除验证保持不变。
- 超过一屏的账号只做了滚动模拟测试；没有验证全部皮肤的真机显示或大规模样本下的误匹配率。CLI 本身始终只读截图。
