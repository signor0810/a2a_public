---
# 個人 template — 複製成 members/memberN.md 後填寫
# 空值一律用 null，不要刪欄位（閘門靠欄位存在與否判斷「已知/未知」）
id: memberN
role: adult              # adult | child | senior
birth: null              # YYYY-MM（只到月，用於推算年齡）
height_cm: null          # ★ 台灣場館門檻多用身高不用年齡（免票/入場限制），須登錄
height_cm_asof: null     # YYYY-MM 量測月份。幼童身高變化快，過期的值不可用

constraints:
  nap: null              # "13:00-15:00"；確認不需要填 false；不知道填 null
  max_leg_minutes: null  # 單段移動上限（分），超過就要中停
  max_walk_minutes: null # 一次連續步行上限（分）
  walk_pace: normal      # slow | normal | fast
  stroller: false        # 需推車 → 轉乘必須有電梯
  wheelchair: false
  stairs_ok: true
  crowd_tolerance: medium   # low | medium | high

diet:
  avoid: []              # 忌口（不吃，非過敏）
  allergies: []          # 過敏（誤食有風險，優先級最高）
  spicy_ok: true

needs: []                # 尿布台 / 兒童椅 / 哺乳室 / 無障礙廁所 / 兒童餐具

driving:
  can_drive: false       # 有駕照且會開（長期事實）
  # 注意：某趟行程的保險是否涵蓋此人 → 寫在 trips/<trip>/bookings.md，不寫這裡
---

## 實測觀察

<!-- 每趟行程後補：幾分鐘後失去耐性、哪種場合撐得住、哪種撐不住 -->

## 備註
