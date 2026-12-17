import { StrictMode } from 'react' /* 화면 초기화에 필요한 React 기능을 불러온다 */
import { createRoot } from 'react-dom/client' /* 화면 초기화에 필요한 client 모듈을 불러온다 */
import { App } from './App' /* 화면 초기화에 필요한 App 모듈을 불러온다 */
import 'bootstrap/dist/css/bootstrap.min.css' /* 화면 초기화 화면에 bootstrap.min.css 스타일을 적용한다 */
import './styles.css' /* 화면 초기화 화면에 styles.css 스타일을 적용한다 */
import './overview.css' /* 화면 초기화 화면에 overview.css 스타일을 적용한다 */
import './workflow.css' /* 화면 초기화 화면에 workflow.css 스타일을 적용한다 */
import './live.css' /* 화면 초기화 화면에 live.css 스타일을 적용한다 */
import './consoleDesign.css' /* 화면 초기화 화면에 consoleDesign.css 스타일을 적용한다 */

createRoot(document.getElementById('root')!).render( /* 화면 초기화에서 createRoot을 호출한다 */
  <StrictMode>{/* 화면 초기화에서 StrictMode를 렌더링한다 */}
    <App />{/* 화면 초기화에서 App을 렌더링한다 */}
  </StrictMode>, /* 화면 초기화 StrictMode를 닫는다 */
) /* 화면 초기화의 인수 구성을 마친다 */
