---
# 家庭 / 群組 template — 複製成 members/familyN.md 後填寫
# 用途：行程只要寫 participants: familyN，閘門自動取成員約束的聯集
id: familyN
members: []              # [member1, member2, ...]

origin: null             # 出發地（完整地址）

defaults:
  transport_pref: []     # 偏好交通方式，依序 [高鐵, 租車, 台鐵, 自駕]
  indoor_first: true     # 室內優先
  avoid_crowds: true
  rain_threshold: 0.6    # 降雨機率超過此值 → 切換室內備案
  meal_first: true       # 餐廳先決（先定餐廳再排景點）

budget:
  per_day: null
  currency: TWD
---

## 備註
