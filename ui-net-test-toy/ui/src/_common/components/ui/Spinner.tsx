import React from "react";

interface SpinnerProps {
  size?: "small" | "medium" | "large";
}

export const Spinner: React.FC<SpinnerProps> = ({ size = "medium" }) => {
  const sizeClasses = {
    small: "w-4 h-4",
    medium: "w-8 h-8",
    large: "w-12 h-12",
  };

  return (
    <div
      className={`inline-block ${sizeClasses[size]} animate-spin rounded-full border-4 border-solid border-current border-r-transparent align-[-0.125em] motion-reduce:animate-[spin_1.5s_linear_infinite]`}
      role="status"
    >
      <span className="sr-only">Loading...</span>
    </div>
  );
};
