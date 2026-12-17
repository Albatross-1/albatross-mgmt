export const formatTime = new Intl.DateTimeFormat('ko-KR', { /* 표시 시각의 formatTime를 정한다 */
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23', timeZone: 'Asia/Seoul', /* hour 항목에 대응하는 값을 지정한다 */
}).format /* 표시 시각의 처리 단계를 마친다 */

export const formatDateTime = new Intl.DateTimeFormat('ko-KR', { /* 표시 시각의 formatDateTime를 정한다 */
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Seoul', /* 날짜 스타일 항목에 대응하는 값을 지정한다 */
}).format /* 표시 시각의 처리 단계를 마친다 */

export const formatDateTimeWithSeconds = new Intl.DateTimeFormat('ko-KR', { /* 표시 시각의 formatDateTimeWithSeconds을 정한다 */
  dateStyle: 'medium', timeStyle: 'medium', hourCycle: 'h23', timeZone: 'Asia/Seoul', /* 날짜 스타일 항목에 대응하는 값을 지정한다 */
}).format /* 표시 시각의 처리 단계를 마친다 */
