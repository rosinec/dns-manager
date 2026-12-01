import {
  Avatar,
  AvatarFallback,
  Button,
  CollapsibleGroup,
  Content,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Header,
  HeaderContent,
  HeaderLeft,
  HeaderRight,
  Muted,
  NavItem,
  Sidebar,
  SidebarContent,
  Skeleton,
  Toaster,
} from "@e-infra/design-system";
import { Globe, LogOut, Moon, Sun } from "lucide-react";
import { createContext, useContext, useState } from "react";
import { Link, Route, Routes, useLocation } from "react-router-dom";
import { api, useLoad, type AppConfig, type Project, type SharedZone, type User } from "./api";
import { ErrorAlert } from "./components/shared";
import { Login } from "./pages/Login";
import { ProjectPage } from "./pages/Project";
import { Projects } from "./pages/Projects";
import { SharedZones } from "./pages/SharedZones";

interface Session {
  user: User;
  projects: Project[] | null;
  reloadProjects: () => Promise<void>;
  /** Shared zones this user may create sub-zones in. */
  sharedZones: SharedZone[];
  reloadSharedZones: () => Promise<void>;
}

const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("No session");
  return session;
}

function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  const toggle = () => {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    try {
      localStorage.setItem("theme", next ? "dark" : "light");
    } catch {
      /* storage unavailable */
    }
    setDark(next);
  };
  return (
    <Button variant="ghost" size="icon" onClick={toggle} aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}>
      {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
    </Button>
  );
}

function Brand() {
  return (
    <Link to="/" className="flex items-center gap-2 font-semibold text-text-heading">
      <Globe className="h-5 w-5 text-primary" />
      DNS Manager
    </Link>
  );
}

function UserMenu({ user }: { user: User }) {
  const initials = user.name
    .split(/\s+/)
    .map((p) => p[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  const logout = async () => {
    await api("POST", "/auth/logout");
    window.location.assign("/");
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Account">
          <Avatar>
            <AvatarFallback>{initials || "?"}</AvatarFallback>
          </Avatar>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuLabel>
          {user.name}
          <Muted className="font-normal">{user.email || user.sub}</Muted>
          {user.is_admin && <Muted className="font-normal">Administrator</Muted>}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void logout()}>
          <LogOut className="h-4 w-4" /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function Shell({ session }: { session: Session }) {
  const { pathname } = useLocation();
  return (
    <SessionContext.Provider value={session}>
      <Header>
        <HeaderContent container={false} className="w-full px-4 md:px-6">
          <HeaderLeft>
            <Brand />
          </HeaderLeft>
          <HeaderRight>
            <ThemeToggle />
            <UserMenu user={session.user} />
          </HeaderRight>
        </HeaderContent>
      </Header>
      <div className="flex">
        <Sidebar className="hidden lg:flex">
          <SidebarContent>
            <CollapsibleGroup title="Projects" defaultOpen>
              <NavItem asChild isActive={pathname === "/"}>
                <Link to="/">All projects</Link>
              </NavItem>
              {session.projects === null && <Skeleton className="h-8 w-full" />}
              {session.projects?.map((p) => (
                <NavItem key={p.id} asChild isActive={pathname === `/projects/${p.id}`}>
                  <Link to={`/projects/${p.id}`}>{p.name}</Link>
                </NavItem>
              ))}
            </CollapsibleGroup>
            {session.user.is_admin && (
              <CollapsibleGroup title="Administration" defaultOpen>
                <NavItem asChild isActive={pathname === "/admin/shared-zones"}>
                  <Link to="/admin/shared-zones">Shared zones</Link>
                </NavItem>
              </CollapsibleGroup>
            )}
          </SidebarContent>
        </Sidebar>
        <main className="min-h-[calc(100vh-4rem)] min-w-0 flex-1 bg-background">
          <Content>
            <Routes>
              <Route path="/" element={<Projects />} />
              <Route path="/projects/:id" element={<ProjectPage />} />
              {session.user.is_admin && <Route path="/admin/shared-zones" element={<SharedZones />} />}
              <Route path="*" element={<ErrorAlert title="Page not found">There is nothing at this address.</ErrorAlert>} />
            </Routes>
          </Content>
        </main>
      </div>
    </SessionContext.Provider>
  );
}

export function App() {
  const config = useLoad<AppConfig>("/api/config");
  const me = useLoad<User>("/api/me");
  const projects = useLoad<Project[]>(me.data ? "/api/projects" : null);
  const shared = useLoad<SharedZone[]>(me.data ? "/api/shared-zones" : null);

  let body;
  if (me.loading || config.loading) {
    body = null;
  } else if (me.data) {
    body = (
      <Shell
        session={{
          user: me.data,
          projects: projects.data,
          reloadProjects: projects.reload,
          sharedZones: shared.data ?? [],
          reloadSharedZones: shared.reload,
        }}
      />
    );
  } else if (me.error?.status === 401 && config.data) {
    body = (
      <>
        <Header>
          <HeaderContent container={false} className="w-full px-4 md:px-6">
            <HeaderLeft>
              <Brand />
            </HeaderLeft>
            <HeaderRight>
              <ThemeToggle />
            </HeaderRight>
          </HeaderContent>
        </Header>
        <main className="bg-background">
          <Content>
            <Login config={config.data} onSignedIn={me.reload} />
          </Content>
        </main>
      </>
    );
  } else {
    body = (
      <main className="bg-background">
        <Content>
          <ErrorAlert title="The service is unavailable">{(me.error ?? config.error)?.message}</ErrorAlert>
        </Content>
      </main>
    );
  }

  return (
    <>
      {body}
      <Toaster position="bottom-right" />
    </>
  );
}
