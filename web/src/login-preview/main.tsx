import { createRoot } from 'react-dom/client'
import { LoginScreen } from './LoginScreen'
import mountainPoster from '../../previews/login/misty-highlands.webp'
import waterVideo from '../../previews/login/water-drops.mp4'
import waterPoster from '../../previews/login/water-drops.webp'

const requested = new URLSearchParams(location.search).get('look')
const look = requested === 'water' || requested === 'original' || requested === 'glass' ? requested : 'silk'
document.documentElement.lang = look === 'original' ? 'ko' : 'en'
document.title = look === 'original' ? 'Albatross · 로그인 시안' : 'Sign in · Albatross'
const backdrop = look === 'original' ? { video: '', poster: mountainPoster, width: 1400, height: 791 }
  : look === 'water' ? { video: waterVideo, poster: waterPoster, width: 1440, height: 900 } : undefined
createRoot(document.getElementById('login-preview')!).render(<LoginScreen look={look} backdrop={backdrop} />)
