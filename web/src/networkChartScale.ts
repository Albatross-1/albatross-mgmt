const minimumNetworkRate = 250_000

export function networkChartLimit(peakBytesPerSecond: number) {
  const multiples = Math.max(1, peakBytesPerSecond / minimumNetworkRate)
  return minimumNetworkRate * 2 ** Math.ceil(Math.log2(multiples))
}
