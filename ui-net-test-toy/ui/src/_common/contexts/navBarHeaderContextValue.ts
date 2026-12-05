import { createContext, useContext, type ReactNode } from "react";

export interface NavBarHeaderContextType {
  headerContent: ReactNode | null;
  setHeaderContent: (content: ReactNode | null) => void;
}

export const NavBarHeaderContext = createContext<NavBarHeaderContextType | undefined>(undefined);

export function useNavBarHeader() {
  const context = useContext(NavBarHeaderContext);
  if (context === undefined) {
    throw new Error("useNavBarHeader must be used within a NavBarHeaderProvider");
  }
  return context;
}
