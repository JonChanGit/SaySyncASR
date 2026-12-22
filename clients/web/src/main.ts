import './styles.css';
import './theme.css';
import { boot } from './family';
void boot().then((ok) => {
  if (ok) void import('./workspace');
});
