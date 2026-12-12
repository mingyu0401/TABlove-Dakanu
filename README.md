# Dakanu 战绩查询

从《卡拉彼丘》对战结算截图识别玩家名，查询 dakanu.cn 上的等级、KD、回合伤害、场次、胜率、隐私保护、最高段位等数据。
效果如图
<img width="2559" height="1439" alt="image" src="https://github.com/user-attachments/assets/548b1706-dfff-454d-8467-7a8c85334fe4" />



## 使用
0. 下载本仓库下的release包
1. 打开 `DakanuQuery.exe`，表格里已经准备好 10 行空位；也可以点“导入截图”或“粘贴截图”（Win+Shift+S 截图后直接点“粘贴截图”）。
2. 截图识别时玩家名会逐行出现，识别完成自动开始查询，每个 ID 间隔 5 秒。
3. 单击任意一行的游戏名或 UID 就能修改，回车后这一行自动重新排队查询；正在查询的行有炫彩描边。
4. 表格最下面一行下方有“添加一行”；左侧“新开查询”会新建一条空白查询历史。
5. 不想用截图时，点“粘贴名单”，每行一个游戏名或 UID。
6. 点“复制文案”把全部结果复制成一段文本；每次查询自动保存到左侧历史记录。
7. 查询失败（站点超时）的行会标红，点“重试失败项”只重查这些行。
8. 拖动表头列边界可以调整列宽。
9. 勾选“LLM 识别”后改用 LLM 接口识别截图（默认关闭，仍使用内置 OCR）。
10. 胡言乱语:-OCR国模建议使用kimi K3.1pro / K3 ,对生僻字 复杂字 符号识别都非常准确.其他国模都不行,K3.1pro在国产多模态模型中OCR能力断档领先.(国外御三家和国模里OCR专精模型未测)

## 说明

- 数据来自 dakanu.cn 公开接口；站点本身偶尔会超时或断开连接，程序会自动重试 3 次，仍失败可稍后点“重试失败项”。
- 没有缓存的玩家会触发服务器刷新，首次查询约需 30 秒以上。
- 截图需包含完整的战绩表（5 行 + 5 行）。程序按“击败/阵亡/助攻”列自动定位每一行，支持不同分辨率和红蓝队上下顺序。
- 识别不准的名字可以直接单击修改；查询时若没有完全同名的玩家，会自动采用最接近的搜索结果，并在状态列和文案里标注“近似匹配”。
- 识别结果会自动去掉游戏名里的空格，并把常见的形近误识别字符 ゝ 修正为 丶、西里尔 о 修正为 o。
- 历史记录保存在 `%APPDATA%\DakanuQuery\history.json`。

## 从源码运行与打包

```
pip install -r requirements.txt
python app.py
pyinstaller --noconfirm --onefile --windowed --name DakanuQuery --icon DakanuQuery.ico --add-data "DakanuQuery.ico;." --add-data "check.png;." --collect-all rapidocr_onnxruntime --collect-all numpy --collect-all onnxruntime --collect-all cv2 app.py
```
