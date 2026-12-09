# ==========================================
# rental_config.py - 核心可調常數與預設資料
# ==========================================

DATA_FILE = "rental_data.json"

# 可調費率與油耗常數（亦可於介面「參數與常數設定」中調整並持久化）
DEFAULT_CONSTANTS = {
    "SCOOTER_KM_PER_L": 30.0,       # 機車油耗 (km/L)
    "CAR_KM_PER_L": 12.0,          # 汽車油耗 (km/L)
    "FUEL_PRICE_PER_L": 35.0,      # 油價 (元/L)
    "TPASS_MONTHLY_RATE": 1200,    # 捷運/通勤月票費率 (元/月)
    "TOP_FLOOR_MULTIPLIER": 1.15,  # 頂樓加蓋耗電乘數
    "WEEKS_PER_MONTH": 4.33,       # 每月平均週數（52週 / 12月 ≈ 4.33）
    "DEFAULT_WORK_DAYS": 22,       # 預設每月通勤天數
}

# 台電住宅非營業用累進級距：(上限度數, 夏月單價, 非夏月單價)
TAIPOWER_TIERS = [
    (120, 1.68, 1.68),
    (330, 2.45, 2.16),
    (500, 3.70, 3.03),
    (700, 5.04, 4.14),
    (1000, 6.24, 5.07),
    (float("inf"), 8.46, 6.63),
]

LIFE_TAG_OPTIONS = [
    "近捷運",
    "近公車站",
    "便利商店/超商",
    "全聯/超市",
    "傳統市場/夜市",
    "公園綠地",
    "學區/校園",
    "醫院/診所",
    "商圈/百貨",
    "健身房/運動中心",
    "垃圾代收",
    "可開伙",
    "可養寵物",
]

MAIN_MODES = [
    "機車",
    "汽車",
    "捷運月票(TPASS)",
    "捷運",
    "公車",
    "步行/腳踏車",
    "其他(自行輸入)",
]

SUB_MODES = [
    "無",
    "公車",
    "捷運",
    "機車",
    "捷運月票(TPASS)",
    "步行/腳踏車",
    "其他(自行輸入)",
]

EXTRA_DEST_MODES = [
    "機車",
    "汽車",
    "捷運",
    "公車",
    "捷運月票(TPASS)",
    "步行/腳踏車",
]

DEFAULT_DATA = {
    "googleMapsApiKey": "",
    "constants": dict(DEFAULT_CONSTANTS),
    "properties": [
        {
            "id": "prop_demo_1",
            "name": "範例A：中山區雙連站套房 (一度6元)",
            "address": "台北市中山區民生西路45巷",
            "listingUrl": "",
            "lifeTags": ["近捷運", "便利商店/超商", "傳統市場/夜市"],
            "sourceText": "租金15000元/月，地址：台北市中山區民生西路45巷，管理費1000元/月，電費一度6元，包水含網路，押金二個月",
            "explicitCosts": {
                "monthlyRent": 15000,
                "managementFee": 1000,
                "waterFee": 0,
                "internetFee": 0,
                "parkingFee": 0,
            },
            "includedAmenities": {
                "hasInternet": True,
                "hasWater": True,
                "hasElectricity": False,
                "isTopFloorAdd": False,
            },
            "electricityRule": {
                "type": "FIXED_FLAT",
                "summerRate": 6.0,
                "nonSummerRate": 6.0,
                "acOnlyRatio": 0.65,
                "sharedMonthlyFee": 0,
            },
            "depositMonths": 2,
            "agentFee": 0,
        },
        {
            "id": "prop_demo_2",
            "name": "範例B：板橋江子翠電梯套房 (台電計費)",
            "address": "新北市板橋區文化路二段182巷",
            "listingUrl": "",
            "lifeTags": ["近捷運", "全聯/超市", "垃圾代收"],
            "sourceText": "月租16500元，地址：新北市板橋區文化路二段182巷，管理費800元，依台電帳單計費，水費100元/月，無附網路，押金2個月",
            "explicitCosts": {
                "monthlyRent": 16500,
                "managementFee": 800,
                "waterFee": 100,
                "internetFee": 0,
                "parkingFee": 0,
            },
            "includedAmenities": {
                "hasInternet": False,
                "hasWater": False,
                "hasElectricity": False,
                "isTopFloorAdd": False,
            },
            "electricityRule": {
                "type": "TAIPOWER",
                "summerRate": 0.0,
                "nonSummerRate": 0.0,
                "acOnlyRatio": 0.65,
                "sharedMonthlyFee": 200,
            },
            "depositMonths": 2,
            "agentFee": 8250,
        },
        {
            "id": "prop_demo_3",
            "name": "範例C：古亭站全包套房 (包水電網路)",
            "address": "台北市中正區羅斯福路二段70號",
            "listingUrl": "",
            "lifeTags": ["近捷運", "學區/校園", "商圈/百貨"],
            "sourceText": "月租18500元，地址：台北市中正區羅斯福路二段70號，租金包水電網路，免管理費，押金2個月",
            "explicitCosts": {
                "monthlyRent": 18500,
                "managementFee": 0,
                "waterFee": 0,
                "internetFee": 0,
                "parkingFee": 0,
            },
            "includedAmenities": {
                "hasInternet": True,
                "hasWater": True,
                "hasElectricity": True,
                "isTopFloorAdd": False,
            },
            "electricityRule": {
                "type": "INCLUDED",
                "summerRate": 0.0,
                "nonSummerRate": 0.0,
                "acOnlyRatio": 0.65,
                "sharedMonthlyFee": 0,
            },
            "depositMonths": 2,
            "agentFee": 0,
        },
    ],
    "habits": {
        "globalHabits": {
            "summerMonthlyKwh": 450,
            "nonSummerMonthlyKwh": 200,
            "acDailyHoursSummer": 8.0,
            "acDailyHoursNonSummer": 2.0,
            "acWatts": 1200,
            "acDaysPerMonth": 28,
            "neededInternetCost": 500,
            "monthlyMiscCost": 0,
            "workDaysPerMonth": 22,
        },
        "propertySpecific": {
            "prop_demo_1": {
                "mainTransport": "捷運",
                "mainTransportCustom": "",
                "subTransport": "無",
                "subTransportCustom": "",
                "originAddress": "台北市中山區民生西路45巷",
                "destAddress": "台北市信義區市府路45號",
                "oneWayKm": 6.5,
                "workDaysPerMonth": 22,
                "monthlyCommuteCost": 880,
                "extraDestinations": [
                    {
                        "label": "健身房",
                        "addressOrNote": "中山運動中心",
                        "mode": "捷運",
                        "oneWayKm": 2.2,
                        "weeklyVisits": 3,
                    }
                ],
                "calcNote": "雙連站→台北101/世貿站 單程20元×2×22天",
            },
            "prop_demo_2": {
                "mainTransport": "捷運月票(TPASS)",
                "mainTransportCustom": "",
                "subTransport": "公車",
                "subTransportCustom": "",
                "originAddress": "新北市板橋區文化路二段182巷",
                "destAddress": "台北市信義區市府路45號",
                "oneWayKm": 11.2,
                "workDaysPerMonth": 22,
                "monthlyCommuteCost": 1200,
                "extraDestinations": [],
                "calcNote": "捷運月票固定 1,200 元",
            },
            "prop_demo_3": {
                "mainTransport": "機車",
                "mainTransportCustom": "",
                "subTransport": "無",
                "subTransportCustom": "",
                "originAddress": "台北市中正區羅斯福路二段70號",
                "destAddress": "台北市信義區市府路45號",
                "oneWayKm": 5.8,
                "workDaysPerMonth": 22,
                "monthlyCommuteCost": 300,
                "extraDestinations": [],
                "calcNote": "機車單程 5.8km (油耗30km/L, 油價35元/L)",
            },
        },
    },
}
