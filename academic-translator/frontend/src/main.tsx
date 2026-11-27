/**
 * 应用入口。
 *
 * 注意：这里**没有**使用 React.StrictMode。
 * StrictMode 会在开发模式下双重挂载 effect，导致 PDF 页面被渲染两次并触发
 * pdf.js 的渲染取消告警，进而干扰文本层的稳定性。生产构建不受影响，
 * 但为保证开发与生产行为一致，这里统一关闭。
 */

import { createRoot } from 'react-dom/client';

import App from './App';
import './styles/index.css';

const container = document.getElementById('root');
if (!container) {
  throw new Error('未找到 #root 挂载点，请检查 index.html。');
}

createRoot(container).render(<App />);
