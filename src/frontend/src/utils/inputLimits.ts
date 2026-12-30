// 가드레일 v3 입력 상한. 백엔드(reviews/schemas.py, legal/router.py)와 같은 값이며, 넘으면 서버가 잘라내지 않고 422로 거절한다
export const INGREDIENT_COUNT_MAX = 20; // 주요 원료 개수
export const INGREDIENT_MAX = 100; // 주요 원료 한 항목
export const PRODUCT_FACT_MAX = 100; // 내용량·소비기한 한 칸
export const OPINION_MAX = 1000; // 법무 검토 의견
