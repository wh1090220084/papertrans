import { BookOpenText, LibraryBig, SlidersHorizontal } from "lucide-react";
import type { PropsWithChildren } from "react";
import { Link } from "react-router-dom";

export function AppShell({ children }: PropsWithChildren) {
  return (
    <div className="app-shell">
      <header className="app-header">
        <Link className="brand" to="/">
          <span className="brand-mark">
            <BookOpenText size={19} strokeWidth={2.2} />
          </span>
          <span>
            <strong>论文翻译</strong>
            <small>PaperTrans</small>
          </span>
        </Link>
        <nav aria-label="主导航">
          <Link to="/">
            <LibraryBig size={17} />
            论文库
          </Link>
        </nav>
      </header>
      <main className="app-main">{children}</main>
      <Link className="corner-settings" to="/settings/model-api" aria-label="模型接口配置">
        <SlidersHorizontal size={16} />
        <span>模型接口</span>
      </Link>
    </div>
  );
}
