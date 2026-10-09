/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./src/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        background: "hsl(222, 47%, 7%)",
        foreground: "hsl(210, 40%, 98%)",
        card: "hsl(222, 47%, 10%)",
        border: "hsl(217, 33%, 18%)",
        primary: {
          DEFAULT: "hsl(217, 91%, 60%)",
          hover: "hsl(217, 91%, 50%)"
        },
        accent: "hsl(262, 83%, 58%)",
        supported: "hsl(142, 71%, 45%)",
        partially_supported: "hsl(38, 92%, 50%)",
        contradicted: "hsl(0, 84%, 60%)",
        unsupported: "hsl(215, 16%, 47%)"
      }
    },
  },
  plugins: [],
};
