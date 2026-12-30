const OPEN = "([{（［｛";
const CLOSE = ")]}）］｝";

/**
 * 원재료 칸 글을 원재료 하나씩 나눈다. 괄호 안의 쉼표는 나누지 않는다.
 * 예: "대두(국산), 혼합제제(정제염, 탄산칼슘)" → ["대두(국산)", "혼합제제(정제염, 탄산칼슘)"]
 */
export function splitIngredients(text: string): string[] {
  const items: string[] = [];
  let depth = 0;
  let current = "";
  for (const char of text) {
    if (OPEN.includes(char)) depth += 1;
    else if (CLOSE.includes(char)) depth = Math.max(0, depth - 1);
    if ((char === "," || char === "，") && depth === 0) {
      items.push(current);
      current = "";
    } else {
      current += char;
    }
  }
  items.push(current);
  return items.map((item) => item.trim()).filter(Boolean);
}
