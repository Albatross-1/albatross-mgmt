import { createRoot } from 'react-dom/client' /* 화면 초기화에 필요한 client 모듈을 불러온다 */
import { LoginScreen } from './LoginScreen' /* 화면 초기화에 필요한 LoginScreen 모듈을 불러온다 */
import mountainPoster from '../../previews/login/misty-highlands.webp' /* 화면 초기화에 필요한 misty-highlands.webp 모듈을 불러온다 */
import waterVideo from '../../previews/login/water-drops.mp4' /* 화면 초기화에 필요한 water-drops.mp4 모듈을 불러온다 */
import waterPoster from '../../previews/login/water-drops.webp' /* 화면 초기화에 필요한 water-drops.webp 모듈을 불러온다 */

const requested = new URLSearchParams(location.search).get('look') /* look 항목을 읽어 요청 값으로 사용한다 */
const look = requested === 'water' || requested === 'original' || requested === 'glass' ? requested : 'silk' /* look 값을 결정할 조건을 비교한다 */
document.documentElement.lang = look === 'original' ? 'ko' : 'en' /* document.documentElement.lang 값을 결정할 조건을 비교한다 */
document.title = look === 'original' ? 'Albatross · 로그인 시안' : 'Sign in · Albatross' /* document.title 값을 결정할 조건을 비교한다 */
const backdrop = look === 'original' ? { video: '', poster: mountainPoster, width: 1400, height: 791 } /* backdrop 값을 결정할 조건을 비교한다 */
  : look === 'water' ? { video: waterVideo, poster: waterPoster, width: 1440, height: 900 } : undefined /* 화면 초기화 조건이 거짓일 때 사용할 값을 정한다 */
createRoot(document.getElementById('login-preview')!).render(<LoginScreen look={look} backdrop={backdrop} />) /* 화면 초기화에서 createRoot을 호출한다 */
