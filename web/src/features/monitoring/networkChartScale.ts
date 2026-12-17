const minimumNetworkRate = 250_000 /* 네트워크 눈금의 minimumNetworkRate를 정한다 */

export function networkChartLimit(peakBytesPerSecond: number) { /* peakBytesPerSecond를 받아 네트워크 눈금의 networkChartLimit 작업을 처리한다 */
  const multiples = Math.max(1, peakBytesPerSecond / minimumNetworkRate) /* max 호출 결과를 multiples 값으로 사용한다 */
  return minimumNetworkRate * 2 ** Math.ceil(Math.log2(multiples)) /* 네트워크 눈금 처리 결과를 호출부에 반환한다 */
} /* networkChartLimit의 처리 범위를 닫는다 */
