import { useState } from 'react';
import { ArrowLeft, ArrowRight } from 'lucide-react';

const MESSAGES = ['Every order, every branch, all in one place.', 'Count your cash drawer with one click.', 'See which drinks your customers love most.'];
const NIGHT = '#2c2747';

/** A sugar palm: a slim trunk with a round crown of fan leaves. */
function Palm({ x, y, height, crown, color }) {
  return (
    <g fill={color}>
      <path d={`M${x - 4} ${y}Q${x + 5} ${y - height / 2} ${x - 2} ${y - height}h5Q${x + 11} ${y - height / 2} ${x + 6} ${y}z`} />
      <g transform={`translate(${x} ${y - height})`}>
        {[-200, -172, -145, -118, -90, -62, -35, -8, 20].map((angle) => (
          <g key={angle} transform={`rotate(${angle})`}><path d={`M0 0L${crown * 0.5} ${-crown * 0.27}L${crown * 0.8} ${-crown * 0.2}L${crown} 0L${crown * 0.8} ${crown * 0.2}L${crown * 0.5} ${crown * 0.27}z`} /></g>
        ))}
      </g>
    </g>
  );
}

/** A coffee branch: pairs of leaves with red cherries where they meet. */
function CoffeeBranch({ transform, leaf, vein }) {
  return (
    <g transform={transform}>
      <path d="M0 0Q14-110 0-226" fill="none" stroke={vein} strokeWidth="4" strokeLinecap="round" />
      {[-34, -84, -134, -184].map((y, i) => {
        const size = 1 - i * 0.14;
        return (
          <g key={y} transform={`translate(${6 - i} ${y}) scale(${size})`}>
            {[-28, 208].map((angle) => (
              <g key={angle} transform={`rotate(${angle})`}><path d="M0 0C22-30 66-30 96 0C66 24 22 24 0 0z" fill={leaf} /><path d="M6 0H84" stroke={vein} strokeWidth="2" /></g>
            ))}
            <circle cx="-8" cy="4" r="9" fill="#c4586a" /><circle cx="8" cy="7" r="9" fill="#d9737c" /><circle cx="0" cy="-8" r="8" fill="#b34a60" />
          </g>
        );
      })}
      <path d="M0-222C-16-244-10-268 0-284C10-268 16-244 0-222z" fill={leaf} />
    </g>
  );
}

/** A BrewPulse shop: cup sign on the roof, striped awning, espresso machine in the window. */
export function Shop() {
  return (
    <g>
      <g fill="none" stroke="#fff" strokeWidth="7" strokeLinecap="round" opacity=".7"><path d="M212 240c-14-18 14-30 0-52" /><path d="M238 232c-16-22 16-36 0-64" /><path d="M264 240c-14-18 14-30 0-52" /></g>
      <path fill={NIGHT} d="M206 318h8v20h-8zM262 318h8v20h-8z" />
      <path fill="none" stroke="#fbeee0" strokeWidth="9" d="M284 268h10a15 15 0 0 1 0 30h-14" />
      <path fill="#fbeee0" d="M190 256h96v26a38 38 0 0 1-38 38h-20a38 38 0 0 1-38-38z" /><path fill="#a5566a" d="M190 270h96v12q0 4-1 8H191q-1-4-1-8z" />

      <path fill="#f6e3d3" d="M142 380h316v232H142z" /><path fill="#e6c9bd" d="M142 380h316v62H142zM142 584h316v28H142z" />
      <path fill="#fbd9a0" d="M166 440h176v96H166z" />
      <g stroke={NIGHT} strokeWidth="2.5"><path d="M204 440v14M254 440v14M304 440v14" /></g><g fill="#a5566a"><path d="M192 466a12 12 0 0 1 24 0zM242 466a12 12 0 0 1 24 0zM292 466a12 12 0 0 1 24 0z" /></g>
      <g fill="#fff3d6"><circle cx="204" cy="468" r="5" /><circle cx="254" cy="468" r="5" /><circle cx="304" cy="468" r="5" /></g>
      <path fill="#5d4a78" d="M180 492h74v9h-6v25h6v10h-74v-10h6v-25h-6z" /><path fill="#cbb9da" d="M192 498h50v7h-50z" /><path fill={NIGHT} d="M200 505h10v7h-10zM224 505h10v7h-10z" /><path fill="#fbeee0" d="M199 518h12v8h-12zM223 518h12v8h-12z" /><path fill="#fbeee0" d="M188 484h12v8h-12zM204 484h12v8h-12zM220 484h12v8h-12z" />
      <path fill="#a5566a" d="M272 514h20l-3 22h-14z" /><path fill="#fbeee0" d="M270 510h24v5h-24z" /><path fill="#7e6699" d="M302 520h18v16h-18z" /><path fill="none" stroke="#7e6699" strokeWidth="3" d="M320 524h5v8h-5" />
      <path fill="#7a4a52" d="M154 536h200v12H154z" /><g stroke="#e0bfb2" strokeWidth="3"><path d="M190 552v32M226 552v32M262 552v32M298 552v32M334 552v32" /></g>
      <path fill="#7a4a52" d="M372 440h66v172h-66z" /><path fill="#fbd9a0" d="M381 450h48v84h-48z" /><path fill="#7a4a52" d="M403 450h4v84h-4z" /><circle cx="428" cy="556" r="4" fill="#fbd9a0" />
      <g transform="translate(405 492)"><path d="M-21-11h42v22h-42z" fill={NIGHT} /><text y="5" textAnchor="middle" fontSize="13" fontWeight="600" fill="#fbeee0">OPEN</text></g>

      {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => <path key={i} fill={i % 2 ? '#fbeee0' : '#a5566a'} d={`M${132 + i * 42} 378h42v40a21 21 0 0 1-42 0z`} />)}
      <path fill={NIGHT} opacity=".14" d="M132 378h336v9H132z" />
      <path fill={NIGHT} d="M134 332h332a8 8 0 0 1 8 8v30a8 8 0 0 1-8 8H134a8 8 0 0 1-8-8v-30a8 8 0 0 1 8-8z" />
      <text x="300" y="364" textAnchor="middle" fontSize="27" fontWeight="600" letterSpacing="1" fill="#fbeee0">BrewPulse</text>

      <path fill="#7a4a52" d="M478 540h42l8 66h-8l-2-12h-38l-2 12h-8z" /><path fill={NIGHT} d="M483 546h32l5 40h-42z" /><path stroke="#fbeee0" strokeWidth="3" strokeLinecap="round" d="M490 556h18M488 566h22M487 576h16" />
    </g>
  );
}

/** Sunset by the river, where the shop has just opened its window. */
function Scene() {
  return (
    <svg className="scene" viewBox="0 0 600 760" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
      <defs>
        <linearGradient id="sky" x2="0" y2="1"><stop stopColor="#a893bd" /><stop offset=".38" stopColor="#dba6ae" /><stop offset=".72" stopColor="#f5cba8" /></linearGradient>
        <linearGradient id="river" x2="0" y2="1"><stop stopColor="#f0c0a6" /><stop offset="1" stopColor="#a47c9f" /></linearGradient>
      </defs>
      <path fill="url(#sky)" d="M0 0h600v760H0z" />
      <g fill="#fdebcb"><circle cx="392" cy="236" r="176" opacity=".16" /><circle cx="392" cy="236" r="142" opacity=".22" /><circle cx="392" cy="236" r="108" /></g>
      <g fill="#fff" opacity=".35"><path d="M40 118h120a14 14 0 0 0 0-28h-22a26 26 0 0 0-50-6a20 20 0 0 0-30 8H40a13 13 0 0 0 0 26z" /><path d="M440 86h96a11 11 0 0 0 0-22h-16a22 22 0 0 0-42-4a16 16 0 0 0-24 6h-14a10 10 0 0 0 0 20z" /></g>
      <path fill="#cb9db2" d="M0 440Q70 356 138 392Q214 318 292 398Q368 336 440 392Q520 330 600 402V560H0z" />
      <path fill="#a983a8" d="M0 492Q84 420 168 466Q262 410 350 470Q452 412 600 480V570H0z" />
      <path fill="#7e6699" d="M0 528Q120 480 236 522Q380 482 600 530V580H0z" />
      <path fill="url(#river)" d="M0 552h600v208H0z" />
      <g stroke="#fdebcb" strokeWidth="4" strokeLinecap="round" opacity=".6"><path d="M330 566h124M352 580h84" /></g>
      <Palm x={62} y={580} height={196} crown={46} color="#5a4a7c" /><Palm x={104} y={580} height={118} crown={32} color="#6b5789" /><Palm x={546} y={580} height={234} crown={50} color="#4d4070" />

      <path fill="#4a3d6b" d="M0 588Q300 552 600 588V760H0z" />
      <Shop />
      <CoffeeBranch transform="translate(40 716) rotate(10) scale(.86)" leaf="#3d3460" vein="#5d5083" />
      <CoffeeBranch transform="translate(590 700) rotate(-6) scale(.62)" leaf="#3d3460" vein="#5d5083" />
      <path fill={NIGHT} d="M0 622Q300 580 600 622V760H0z" />
    </svg>
  );
}

export default function LoginArt() {
  const [now, setNow] = useState(0);
  const move = (by) => setNow((now + by + MESSAGES.length) % MESSAGES.length);
  return (
    <div className="login-art">
      <Scene />
      <div className="art-text">
        <p aria-live="polite">{MESSAGES[now]}</p>
        <div><button type="button" onClick={() => move(-1)} aria-label="Previous message"><ArrowLeft size={18} /></button><button type="button" onClick={() => move(1)} aria-label="Next message"><ArrowRight size={18} /></button></div>
      </div>
    </div>
  );
}
