import { useState, ReactNode } from "react";
import { NavBarHeaderContext } from "./navBarHeaderContextValue";

export function NavBarHeaderProvider({ children }: { children: ReactNode }) {
  const [headerContent, setHeaderContent] = useState<ReactNode | null>(null);

  return (
    <NavBarHeaderContext.Provider value={{ headerContent, setHeaderContent }}>{children}</NavBarHeaderContext.Provider>
  );
}
