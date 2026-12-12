import { useEffect, useState } from 'react'
import { watchVisibility } from './polling'

export function usePageVisible() {
  const [visible, setVisible] = useState(() => !document.hidden)
  useEffect(() => {
    const stop = watchVisibility(setVisible)
    setVisible(!document.hidden)
    return stop
  }, [])
  return visible
}
