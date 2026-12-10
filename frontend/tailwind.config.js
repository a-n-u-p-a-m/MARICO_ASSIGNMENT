/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      colors: {
        marico: {
          blue: "#005BAC",
          navy: "#003B73",
          teal: "#00A88F",
          amber: "#F59E0B",
        },
      },
    },
  },
  plugins: [],
};
