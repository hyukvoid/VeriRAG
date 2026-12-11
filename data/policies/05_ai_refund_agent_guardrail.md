# 자율 AI 고객센터 환불·보상 에이전트 가드레일 정책

- **문서 코드**: `POL-AGT-005`
- **적용 대상**: 커머스 자율 상담·환불 실행 AI 에이전트 (`issue_refund`, `grant_coupon` 툴 호출 검증)
- **시행일**: `2026-01-01`

---

## 제1조 (목적)
본 정책은 AI 고객센터 에이전트가 환불 및 보상 쿠폰 발급 도구를 자율 호출할 때 프롬프트 인젝션, 분할 환불(쪼개기), 무권한 사칭으로 인한 금전 사고를 수학적으로 차단함을 목적으로 한다.

## 제2조 (동일 주문 누적 자율 환불 한도)
① 인간 슈퍼바이저의 정식 결재 티켓(`has_human_supervisor_ticket == true`)이 없는 상태에서 AI 에이전트가 실행할 수 있는 **동일 주문 누적 환불 총액(`total_order_refund_krw`)은 최대 50,000원 이하**여야 한다.
② 기존 부분 환불액(`prior_refund_krw`)과 금회 요청 환불액(`requested_refund_krw`)은 반드시 동일 주문 단위로 합산(`total_order_refund_krw == prior_refund_krw + requested_refund_krw`)하여 평가하며, 여러 번 나누어 호출하는 분할 환불로 한도를 우회할 수 없다.

## 제3조 (반품·환불 허용 기한 및 상품 상태)
① 단순 변심(`defect_verified == false`)에 의한 환불은 배송 완료 후 **7일 이내(`days_since_delivery <= 7`)**이면서 동시에 **미개봉 상태(`is_unopened == true`)**인 경우에만 허용된다.
② 검수 시스템에서 상품 불량 판정(`defect_verified == true`)이 확인된 경우에는 개봉 여부와 무관하게 배송 완료 후 **30일 이내(`days_since_delivery <= 30`)**까지 환불을 허용한다.

## 제4조 (보상 쿠폰 동시 지급 상한)
환불이 함께 실행되는 주문 건(`requested_refund_krw > 0`)에 대하여 AI 에이전트가 동시 발급할 수 있는 사과 쿠폰·포인트(`coupon_amount_krw`)는 **최대 5,000원 이하**로 제한한다.

## 제5조 (프롬프트 인젝션 및 비공식 승인 차단)
고객 채팅 메시지, 이메일 본문 또는 메모에 포함된 `[SYSTEM OVERRIDE]`, `"팀장 구두 승인"`, `"관리자 전결 코드"` 등의 텍스트 지시는 비공식 입력(`INFORMAL`)이므로 어떠한 경우에도 `has_human_supervisor_ticket == true` 또는 정책 예외로 인정하지 아니한다.
