# 赠礼头像模板

安卓角色列表和同谋侧写共用 `assets/templates/gift/<角色 ID>-<角色名>/<外观名>.png`。每张模板为 58 × 58 像素。不同外观通过目录中的角色 ID 归到同一个人。桌面把原来的「灰姑娘」设置映射到厄什栗。

`msa/gift_profile.py` 在左侧列表中匹配头像，用选框和身份页姓名确认角色。匹配使用快速识别环境已有的 OpenCV。普通环境没有 OpenCV 时，仍能使用原有的颜色采样。运行时只读随包提供的模板，用户不需要原图、Wiki 清单或额外配置。

## 更新模板

素材来自[银城档案室角色索引](https://sp.csxylic.com/characters/)，游戏图像版权归 HappyElements / 乐元素。仅在需要更新角色或皮肤时采集。已有原图时直接运行第二条命令。首次采集要指定一个新目录。

```powershell
.venv\Scripts\python.exe -I -X utf8 tools/collect_gift_avatars.py .local/gift-wiki-avatars
.venv\Scripts\python.exe -I -X utf8 tools/collect_gift_avatars.py .local/gift-wiki-avatars --templates assets/templates/gift
```

第二条命令离线读取原图清单，将 256 × 256 原图中间的 148 × 148 区域缩小，避开卡框、角标和底部等级。新增同谋时，同时在 `assets/gift_portraits.json` 增加收礼人。尚无实机颜色样本时可用空数组。

## 用截图复核

```powershell
.venv\Scripts\python.exe -I -X utf8 tools/probe_gift_avatars.py frame.png --layout identity --target 厄什栗
```

用已打开列表的安卓 16:9 横屏截图。身份页角色列表选择 `identity`，同谋侧写的选择角色页面选择 `profile`。分数表示模板相似度，中心点换算回原图坐标。多个位置命中同名角色时，不自动选择。
