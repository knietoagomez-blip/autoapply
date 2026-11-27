import React from "react";
import { createRoot } from "react-dom/client";
import Select from "react-select";
import AsyncSelect from "react-select/async";

const o = a => a.map(x => ({ value: x, label: x }));
const YN = o(["Yes", "No"]);
const schools = [];
for (let i = 0; i < 300; i++) schools.push("Academy " + String(i).padStart(3, "0"));
schools.push("Rutgers, the State University of New Jersey - Camden", "Rutgers, the State University of New Jersey - Newark", "Rutgers, the State University of New Jersey - New Brunswick", "Princeton University");
const COUNTRIES = o(["Afghanistan", "Canada", "Mexico", "United Kingdom", "United States", "United States Minor Outlying Islands", "Uruguay"]);
const DISC = o(["Accounting", "Biology", "Business Administration", "Computer Science", "Economics", "Finance", "History", "Mathematics"]);
const DEG = o(["High School", "Associate's Degree", "Bachelor's Degree", "Master's Degree", "Master of Business Administration (M.B.A.)", "Doctor of Philosophy (Ph.D.)"]);
const HEAR = o(["Career Fair", "Employee Referral", "Job Board", "Secretariat Website", "Social Media", "Other"]);
const DECL = o(["Male", "Female", "Decline To Self Identify"]);
const HISP = o(["Yes", "No", "Decline To Self Identify"]);
const VET = o(["I am not a protected veteran", "I identify as one or more of the classifications of protected veteran", "I don't wish to answer"]);

window.chosen = {};
function Field({ id, label, options, required, async }) {
  const props = {
    inputId: id, classNamePrefix: "select", className: "select-shell", required, placeholder: "Select...",
    "aria-labelledby": id + "-label",
    onChange: v => (window.chosen[id] = v && v.label),
  };
  const load = q => new Promise(r => setTimeout(() => r(o(schools.filter(s => s.toLowerCase().includes(q.toLowerCase())).slice(0, 50))), 400));
  return (
    <div className="field-wrapper"><div className="select"><div className="select__container">
      <label id={id + "-label"} htmlFor={id} className="label select__label">{label}{required && <span aria-hidden="true">*</span>}</label>
      {async ? <AsyncSelect {...props} cacheOptions defaultOptions={o(schools.slice(0, 50))} loadOptions={load} /> : <Select {...props} options={options} />}
    </div></div></div>
  );
}
const T = ({ id, label, type = "text", req }) => (
  <div className="field-wrapper"><label id={id + "-label"} htmlFor={id}>{label}{req && <span aria-hidden="true">*</span>}</label>
    <input id={id} type={type} className="input input__single-line" /></div>);

function App() {
  return (<form>
    <T id="first_name" label="First Name" req /><T id="last_name" label="Last Name" req /><T id="email" label="Email" req />
    <Field id="country" label="Country" options={COUNTRIES} />
    <T id="phone" label="Phone" type="tel" />
    <div className="education">
      <Field id="school--0" label="School" required async />
      <Field id="degree--0" label="Degree" options={DEG} required />
      <Field id="discipline--0" label="Discipline" options={DISC} required />
      <T id="start-year--0" label="Start date year" type="number" req />
      <T id="end-year--0" label="End date year" type="number" req />
    </div>
    <T id="question_1" label="LinkedIn Profile" /><T id="question_2" label="Website" />
    <T id="question_3" label="Please provide your full mailing address" req />
    <Field id="question_4" label="Have you ever previously worked for Secretariat?" options={YN} required />
    <Field id="question_5" label="How did you hear about us?" options={HEAR} required />
    <Field id="question_6" label="Are you authorized to work in the US?" options={YN} required />
    <Field id="question_7" label="Will you require sponsorship to work in the US at any time in the future?" options={YN} required />
    <Field id="question_8" label="Did you attend or are you attending university on a F-1 student visa?" options={YN} required />
    <div className="field-wrapper"><label htmlFor="question_9">If you are attending school on an F-1 visa and do not need sponsorship once your CPT/OPT expires, please clarify why you do not need sponsorship</label><textarea id="question_9" /></div>
    <Field id="gender" label="Gender" options={DECL} />
    <Field id="hispanic_ethnicity" label="Are you Hispanic/Latino?" options={HISP} />
    <Field id="veteran_status" label="Veteran Status" options={VET} />
    <button type="button">Submit application</button>
  </form>);
}
createRoot(document.getElementById("root")).render(<App />);
