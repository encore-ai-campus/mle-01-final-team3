MATCH (p:Product {product_category:'CHILD_PREFERRED_FOOD'})
     RETURN p.product_id AS 제품ID, p.quality_certified AS 품질인증,
            p.high_calorie_low_nutrition AS 고열량저영양여부,
            '가상 플래그; 실제 법령·제품 데이터와 별도 대조 필요' AS 검증한계, p.data_status AS 데이터구분
