# KLBQ赛前分析

从《卡拉彼丘》对战结算截图识别玩家名，查询 dakanu.com 上该玩家本赛季**排位爆破**的等级、KD、回合伤害、场次、胜率、隐私保护、最高段位等数据。程序文件名为 `DakanuQuery.exe`，界面与分享文案使用名称「KLBQ赛前分析」。

## 使用

1. 打开 `DakanuQuery.exe`，表格里已经准备好 10 行空位；也可以点“导入截图”或“粘贴截图”（Win+Shift+S 截图后直接点“粘贴截图”）。
2. 截图识别时玩家名会逐行出现，识别完成自动开始查询，每个 ID 间隔 5 秒。
3. 单击任意一行的游戏名或 UID 就能修改，回车后这一行自动重新排队查询；正在查询的行有炫彩描边。
4. 表格最下面一行下方有“添加一行”；左侧“新开查询”会新建一条空白查询历史。
5. 不想用截图时，点“粘贴名单”，每行一个游戏名或 UID。
6. 点“复制文案”把全部结果复制成一段文本；每次查询自动保存到左侧历史记录。
7. 查询失败（站点超时）的行会标红，点“重试失败项”只重查这些行；选中任意一行点“重查选中”会跳过缓存，请求服务器刷新这一行的最新数据。
8. 拖动表头列边界可以调整列宽。
9. 勾选“LLM 识别”后改用 LLM 接口识别截图（默认关闭，仍使用内置 OCR）；点左下角“设置”可以修改接口地址、API 密钥和模型，并可测试连接、获取模型列表。
10. 设置分“外观 / 通用 / LLM 识别 / 关于”四页；外观页可切换浅色、深色、跟随系统，以及 5 种主题色；“通用”页可设置最小化到托盘、打开存储目录。
11. 首页右上角也有“浅色 / 跟随系统 / 深色”三态开关，切换时从开关处圆形扩散；默认跟随系统，切换后会自动保存。
12. 左侧“打开存储目录”可以直接打开历史记录和缓存所在的文件夹。
13. 页脚和设置“关于”页提供 GitHub 仓库与 dakanu.com 的快速入口，并注明数据来源致谢。

## 说明

- 数据来自 dakanu.com 公开接口，采用网站“排位”页签的排位爆破口径；站点本身偶尔会超时或断开连接，程序会自动重试 3 次，仍失败可稍后点“重试失败项”。
- 服务器端没有缓存的玩家会触发刷新，首次查询约需 30 秒以上。
- 同一个游戏名在 12 小时内查询成功过时，会直接使用本地缓存并跳过网络查询，状态列显示“缓存”；手动修改后重新排队、点“重试失败项”会跳过本地缓存。点“重查选中”会请求服务器刷新，若上游服务繁忙则继续显示原数据，并在状态列标注“更新未完成”。
- 本赛季没有排位爆破数据的玩家会显示“无排位数据”，不会拿全部模式的数据顶替。
- 截图需包含完整的战绩表（5 行 + 5 行）。程序按“击败/阵亡/助攻”列自动定位每一行，支持不同分辨率和红蓝队上下顺序。
- 识别不准的名字可以直接单击修改；查询时若没有完全同名的玩家，会自动采用最接近的搜索结果，并在状态列和文案里标注“近似匹配”。
- 识别结果会自动去掉游戏名里的空格，并把常见的形近误识别字符 ゝ 修正为 丶、西里尔 о 修正为 o。
- LLM 识别默认调用 `http://127.0.0.1:3425/v1` 的 `auto/glm-5.3-flash`，可在“设置”中修改；环境变量 `DAKANU_LLM_BASE_URL` / `DAKANU_LLM_API_KEY` / `DAKANU_LLM_MODEL` 作为未保存设置时的默认值。
- 界面使用随包分发的自定义鼠标指针（箭头、文本、手型）。
- 历史记录和 12 小时缓存保存在程序目录的 `DakanuQuery_data` 文件夹（`history.json`、`cache.json`）；首次运行会把原来 `%APPDATA%\DakanuQuery\history.json` 的历史迁移过来。程序目录不可写时自动回退到 `%APPDATA%\DakanuQuery`。
- 设置保存在 `%APPDATA%\DakanuQuery\settings.json`（包含主题模式和主题色）。

## 开源协议与致谢

本项目使用 [GNU General Public License v3.0](LICENSE) 开源，源码地址：https://github.com/mingyu0401/dakanu-query 。

战绩数据来自 [dakanu.com](https://www.dakanu.com/) 的公开接口，感谢站方长期维护；本程序与 dakanu.com 无隶属关系。

## 从源码运行与打包

```
pip install -r requirements.txt
python app.py
pyinstaller --noconfirm --onefile --windowed --name DakanuQuery --icon DakanuQuery.ico --add-data "DakanuQuery.ico;." --add-data "check.png;." --add-data "github.png;." --add-data "globe.png;." --add-data "sun.png;." --add-data "monitor.png;." --add-data "moon.png;." --add-data "cursors;cursors" --collect-all rapidocr_onnxruntime --collect-all numpy --collect-all onnxruntime --collect-all cv2 app.py
```
