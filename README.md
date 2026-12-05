# K-POP Planner｜Streamlit 整合版

本專題依據小組 PDF 內的三份程式重構，將 **預算、網路爬蟲、活動搜尋/勾選** 合併在 `app.py`。附基本月曆預覽，方便未來和行事曆組員整合。

## 檔案

- `app.py`：**主程式**（在 Streamlit 執行這一個檔案）
- `requirements.txt`：Streamlit、pandas、requests、BeautifulSoup 套件清單
- `sample_activities.csv`：完全虛構的測試資料
- `tests/test_core.py`：預算、日期、爬蟲欄位及 SQLite/CSV 邏輯測試
- `activities.csv`：點擊「更新網路活動資料」後，由爬蟲建立或更新
- `kpop_planner.db`：點擊更新後，自動建立的 SQLite 本地資料檔

## 最簡單的完整 Streamlit 執行方式

1. 將資料夾中的檔案放入同一個資料夾（測試檔放在 `tests/`）。
2. 開啟電腦「終端機」或 VS Code Terminal，進入這個資料夾。
3. 執行：

   ```bash
   python -m pip install -r requirements.txt
   python -m streamlit run app.py
   ```

4. Streamlit 會提供本機網頁網址。最初若沒有 `activities.csv`，會自動選擇**示範資料模式**。

**如果不想安裝程式：** 可以將專案檔案直接上傳 GitHub，再以 Streamlit Community Cloud 部署 `app.py`。單純貼程式到 Streamlit 官網的 Playground 不適合此完整版，因為此專案含外部套件、CSV、SQLite 與網路抓取。

## 操作方式

1. 左側輸入總預算，例如 `15000`。
2. 輸入韓團名稱（示範模式可試 `TWICE`、`IVE`、`AESPA`），勾選演唱會／見面會／專輯類別，點擊**搜尋活動**。
3. 在右側勾選活動：摘要區的已選數、總花費、剩餘預算會**立即更新**。跨韓團搜尋時，之前勾選的項目會保留。
4. 若加總金額高於預算，顯示 **「總花費已超出預算！」** 及超出金額；否則顯示 **「計畫可行」** 和剩餘金額。
5. 按「將選取的活動加入行事曆」會把已勾選項目儲存在 `st.session_state.confirmed_events`，並顯示基本月曆預覽。進階行事曆功能可由另一位組員接續開發。
6. 需嘗試抓取公開網站資料時，按左側 **更新網路活動資料**，等更新完成後**取消**「使用示範資料」的勾選，切換到 `activities.csv`。

## 組員程式整合方式

統一使用以下資料欄位：

| 欄位 | 意思 |
| --- | --- |
| `event_id` | 每個活動/專輯的唯一 ID |
| `group` | 團體名稱，例如 `TWICE` |
| `activity_name` | 活動或專輯名稱 |
| `date` | 日期字串，`YYYY-MM-DD` |
| `type` | `演唱會`、`見面會`、`專輯` |
| `price` | 新臺幣整數，**0 表示尚未公布** |
| `venue` | 活動地點；可留空 |
| `source_url` | 資料來源網址；可留空 |
| `updated_at` | 更新時間；可留空 |

原始爬蟲輸出只包含六個欄位；整合版額外保留 `venue/source_url/updated_at`，才能在前端呈現地點和官方來源。舊版六欄 CSV 仍能讀取，缺少的地點會顯示 `—`。

**勾選狀態**存在 `st.session_state.selected_ids`；**行事曆確認清單**存在 `st.session_state.confirmed_events`。預算計算由 `total_of_selected()` 處理。

## 與原始 PDF 相比的主要修正

- 僅在一處呼叫 `st.set_page_config()` 和 `st.title()`，避免重複渲染。
- 原先預算程式對固定清單加總，改成對**真正勾選的活動**加總。
- 原先的 checkbox 程式在列表上方就計算，可能造成數字落後一次互動；使用 `on_change` 回呼先更新勾選狀態，確保摘要即時反映。
- `search_clicked` 不再是無效按鈕：按搜尋會更新搜尋條件，保留跨團體勾選結果。
- 資料爬蟲本身取得最多兩年資料；網站依專題要求**只顯示未來六個月**。
- 對於 `price=0`（未知價格），不再誤判為免費，也不會錯誤宣稱一定在預算內。
- 爬蟲改為**按鈕觸發**，避免使用者每次勾選時被網路請求卡住。

## 注意事項與限制

- **示範資料是虛構的，不能當真實演唱會或票價。**
- 票價若有多種座位，依原爬蟲邏輯使用來源抓到的**最低價格**，不代表搶票時一定能買到此票價。
- 專輯頁如果找不到真正的發售日，沿用原爬蟲的**資料蒐集日期**，不能視為確認的發售日。
- 外部網站（TicketTW、K-MONSTAR）的 HTML 或 JSON 格式可能改變，也可能拒絕網路請求；爬蟲**不保證**成功或資料完整，使用時請核對公告來源。若新資料抓不到，會保留既有 CSV。
- 部署在免費雲端時，**SQLite / CSV 本地寫入通常不是持久儲存**；正式長期使用應另行設計持久化資料來源。課堂展示可使用已驗證的 CSV。
- 目前只計算已選項目的票價，不包含交通、住宿、手續費；未公布價格不計入加總，會顯示警告。
- 沒有帳號系統：勾選狀態存在本次 Streamlit session，重新整理或結束 session 可能遺失。

## 測試

安裝 `requirements.txt` 後執行：

```bash
python -m unittest discover -s tests -v
```

已提供測試案例：
- 選兩場（5,800 + 4,200 = 10,000），預算 15,000，剩下 5,000。
- 選三場（加上 6,500 = 16,500），超出 1,500。
- 包含未公布價格（0）的活動，提示無法確定預算是否可行。
- 月份加法、爬蟲欄位擷取及 SQLite 防重複寫入 / CSV 匯出。

