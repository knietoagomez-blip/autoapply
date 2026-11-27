import React from "react";
import { createRoot } from "react-dom/client";
import Select from "react-select";

const o = a => a.map(x => ({ value: x, label: x }));
window.chosen = {};
function Multi({ id, label, options }) {
  return (<div className="field-wrapper"><div className="select__container">
    <label id={id + "-label"} htmlFor={id} className="label select__label">{label}</label>
    <Select inputId={id} classNamePrefix="select" isMulti options={o(options)} aria-labelledby={id + "-label"}
      onChange={v => (window.chosen[id] = (v || []).map(x => x.label))} />
  </div></div>);
}
function App() {
  return (<div>
    <Multi id="skills" label="Skills" options={["Bloomberg", "Excel", "Financial Modeling", "PowerPoint", "Python", "SQL", "VBA"]} />
    <Multi id="langs" label="Languages" options={["English", "French", "Mandarin", "Portuguese", "Spanish"]} />
    <Multi id="offices" label="Which offices are you interested in?" options={["Boston", "Chicago", "New York", "San Francisco"]} />
  </div>);
}
createRoot(document.getElementById("react")).render(<App />);
