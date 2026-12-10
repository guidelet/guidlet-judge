import { createContext, useContext, useEffect, useState } from "react";
import { NavLink, Route, Routes, useNavigate, Link, Navigate } from "react-router-dom";
import { api, Me } from "./api";
import Problems from "./pages/Problems";
import Home from "./pages/Home";
import Solve from "./pages/Solve";
import SubmissionPage from "./pages/Submission";
import Submissions from "./pages/Submissions";
import Roadmap from "./pages/Roadmap";
import MyProblems from "./pages/MyProblems";
import Login from "./pages/Login";
import Admin from "./pages/Admin";
import Account from "./pages/Account";
import Profile from "./pages/Profile";
import Contests, { ContestPage } from "./pages/Contests";
import { ThemeToggle } from "./theme";
import Avatar from "./components/Avatar";
import { Logo, Empty } from "./components/Brand";

type Ctx = { me: Me; setMe: (m: Me) => void; tags: Record<string, string> };
export const AppCtx = createContext<Ctx>({ me: null, setMe: () => {}, tags: {} });
export const useApp = () => useContext(AppCtx);
export const tagVi = (tags: Record<string, string>, t: string) => tags[t] || t;

export default function App() {
  const [me, setMe] = useState<Me>(null);
  const [ready, setReady] = useState(false);
  const [tags, setTags] = useState<Record<string, string>>({});
  const nav = useNavigate();
  useEffect(() => { if (me?.must_change_password && location.pathname !== "/tai-khoan") nav("/tai-khoan"); }, [me]);
  useEffect(() => { api<Me>("/api/me").then(setMe).catch(() => {}).finally(() => setReady(true)); api("/api/tags").then(setTags).catch(() => {}); }, []);
  const logout = async () => { await api("/api/auth/logout", { method: "POST" }); setMe(null); nav("/"); };
  return (
    <AppCtx.Provider value={{ me, setMe, tags }}>
      <div className="app">
        <header className="top">
          <Link to="/" className="logo" aria-label="Guidelet OJ, trang chủ"><Logo /></Link>
          <nav>
            <NavLink to="/" end className={({ isActive }) => isActive || location.pathname.startsWith("/chat/") ? "active" : ""}>Guidelet AI</NavLink>
            <NavLink to="/bai-tap">Bài tập</NavLink>
            <NavLink to="/cuoc-thi">Cuộc thi</NavLink>
            <NavLink to="/lo-trinh">Lộ trình</NavLink>
            <NavLink to="/bai-nop">Bài nộp</NavLink>
            {me?.role === "ADMIN" && <NavLink to="/quan-tri">Quản trị</NavLink>}
          </nav>
          <div className="right">
            <ThemeToggle />
            {me ? <>
              <Link to={`/u/${me.username}`} className="muted small" style={{ whiteSpace: "nowrap" }}>{me.display_name}</Link>
              <Link to={`/u/${me.username}`} className="avlink" title="Trang cá nhân"><Avatar name={me.display_name} src={me.avatar} size={30} /></Link>
              <button className="btn ghost small" onClick={logout}>Đăng xuất</button>
            </> : ready && <Link className="btn primary" to="/dang-nhap">Đăng nhập</Link>}
          </div>
        </header>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/chat/:id" element={<Home />} />
          <Route path="/bai-tap" element={<Problems />} />
          <Route path="/bai/:slug" element={<Solve />} />
          <Route path="/bai-nop" element={<Submissions />} />
          <Route path="/bai-nop/:id" element={<SubmissionPage />} />
          <Route path="/lo-trinh" element={<Roadmap />} />
          <Route path="/tao-de" element={<Navigate to="/" replace />} />
          <Route path="/de-cua-toi" element={<MyProblems />} />
          <Route path="/dang-nhap" element={<Login />} />
          <Route path="/tai-khoan" element={<Account />} />
          <Route path="/u/:username" element={<Profile />} />
          <Route path="/cuoc-thi" element={<Contests />} />
          <Route path="/cuoc-thi/:key" element={<ContestPage />} />
          <Route path="/quan-tri/*" element={<Admin />} />
          <Route path="*" element={<div className="page"><Empty title="Không có trang này"><Link to="/">Về trang chủ</Link></Empty></div>} />
        </Routes>
      </div>
    </AppCtx.Provider>
  );
}

export function NeedLogin({ what }: { what: string }) {
  return <Empty title={`Đăng nhập để ${what}`}><Link to="/dang-nhap">Đăng nhập hoặc tạo tài khoản</Link></Empty>;
}
