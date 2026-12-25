/* The lit line and its orb, as in the main window (widgets/horizon.py and widgets/voice_orb.py).

   The line is the connection: it runs out from the orb when the computer is there and draws back
   when it is lost. While the user speaks, ripples run into the orb; while the assistant answers,
   swells run out of it; a bead travels while it thinks or acts. Nothing is drawn while nothing
   moves, and with reduced motion each state is a still picture. */
'use strict';

const LitLine = (() => {
  const FLOW = 620, MOMENT = .02;         // pixels a second that sound travels; seconds between two levels
  const PAST = 48, TALLEST = 26;          // remembered levels; the highest wave in pixels

  // On the line: rest = height without sound, loud = how much sound raises it, swell = 0 short … 1 long
  // waves, way = -1 into the orb, 1 out of it. In the orb: water = how clearly it is seen (at rest the
  // glass is empty and holds the sign of a button), high = height of the horizon, react = what sound
  // adds, waves = ripples across, speed = travel. warm = 0 cool … 1 amber, glow = halo.
  const LOOKS = {
    off:       { rest: 0,   loud: 0, swell: 1, way: 1,  water: 0, high: 0,   react: 0,   waves: 1,   speed: 0,   warm: 0, glow: 0 },
    idle:      { rest: 0,   loud: 0, swell: 1, way: 1,  water: 0, high: 0,   react: 0,   waves: .8,  speed: 0,   warm: 0, glow: .5 },
    listening: { rest: 1.3, loud: 1, swell: 0, way: -1, water: 1, high: .07, react: .55, waves: 2.1, speed: 6,   warm: 0, glow: .75 },
    thinking:  { rest: 0,   loud: 0, swell: 1, way: 1,  water: 1, high: .12, react: 0,   waves: 1,   speed: 2.4, warm: 0, glow: .5 },
    acting:    { rest: 0,   loud: 0, swell: 1, way: 1,  water: 1, high: .12, react: 0,   waves: 1,   speed: 2.4, warm: 1, glow: .6 },
    speaking:  { rest: 9,   loud: 0, swell: 1, way: 1,  water: 1, high: .26, react: 0,   waves: 1.1, speed: 4.4, warm: 1, glow: .9 },
    error:     { rest: 0,   loud: 0, swell: 1, way: 1,  water: 1, high: 0,   react: 0,   waves: 1,   speed: 0,   warm: 0, glow: .3 },
  };
  const MOVING = ['listening', 'thinking', 'acting', 'speaking'];
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  const light = matchMedia('(prefers-color-scheme: light)');

  const COOL = [147, 168, 246], WARM = [217, 171, 107];  // of the water; the glass is dark in both themes
  const rgb = text => [1, 3, 5].map(at => parseInt(text.slice(at, at + 2), 16));
  const mix = (a, b, part) => a.map((value, at) => Math.round(value + (b[at] - value) * part));
  const ink = (colour, alpha) => `rgba(${colour.join()},${Math.max(0, Math.min(1, alpha))})`;

  return class LitLine {
    /** `radius`: of the orb; `inset`: how far from the sides the line ends. */
    constructor(canvas, radius = 30, inset = 0) {
      this.canvas = canvas;
      this.pen = canvas.getContext('2d');
      this.radius = radius;
      this.inset = inset;
      this.state = 'off';
      this.look = { ...LOOKS.off };
      this.reach = this.goal = 0;      // how far the line has run out
      this.level = this.sound = 0;     // of the microphone, as it came and smoothed
      this.past = new Array(PAST).fill(0);
      this.moment = this.travel = this.clock = this.bead = 0;
      this.held = false;               // a paused task: the bead stands still
      this.frame = 0;
      new ResizeObserver(() => this.measure()).observe(canvas);
      for (const setting of [still, light]) setting.addEventListener('change', () => this.wake());
      this.measure();
    }

    show(state, { connected = true, held = false, inset = this.inset } = {}) {
      if (LOOKS[state].way !== LOOKS[this.state].way) this.past.fill(0);
      Object.assign(this, { state, held, inset, goal: connected ? 1 : 0 });
      this.wake();
    }

    measure() {
      const { clientWidth: wide, clientHeight: tall } = this.canvas, fine = Math.min(3, devicePixelRatio || 1);
      this.canvas.width = Math.round(wide * fine);
      this.canvas.height = Math.round(tall * fine);
      this.pen.setTransform(fine, 0, 0, fine, 0, 0);
      Object.assign(this, { wide, tall });
      this.paint();
    }

    wake() {
      if (still.matches) this.settle();
      else if (!this.frame) {
        this.last = performance.now();
        this.frame = requestAnimationFrame(now => this.step(now));
      }
    }

    settle() {
      cancelAnimationFrame(this.frame);
      this.frame = 0;
      this.look = { ...LOOKS[this.state] };
      this.reach = this.goal;
      this.sound = 0;
      this.travel = 1.5 * Math.PI;     // the crest stands in the middle
      this.bead = 1 / 3;
      this.clock = 0;
      this.paint();
    }

    step(now) {
      const dt = Math.min(.1, (now - this.last) / 1000), goal = LOOKS[this.state];
      this.last = now;
      let moving = MOVING.includes(this.state) && !(this.held && this.state === 'acting');
      const ease = 1 - Math.exp(-dt / .14);
      for (const name in goal) {
        const way = goal[name] - this.look[name];
        this.look[name] += way * ease;
        if (Math.abs(way) > .004) moving = true;
      }
      const away = this.goal - this.reach;
      this.reach += away * (1 - Math.exp(-dt / .19));
      if (Math.abs(away) > .003) moving = true;
      else this.reach = this.goal;
      this.sound += (this.level - this.sound) * (1 - Math.exp(-dt / (this.level > this.sound ? .035 : .22)));
      this.travel = (this.travel + dt * this.look.speed) % (2 * Math.PI);
      this.clock += dt;
      if (!this.held) this.bead = (this.bead + dt / (this.state === 'acting' ? 1.5 : 3.2)) % 1;
      for (this.moment += dt; this.moment >= MOMENT; this.moment -= MOMENT) {
        this.past.unshift(this.sound);
        this.past.pop();
      }
      this.paint();
      this.frame = moving ? requestAnimationFrame(next => this.step(next)) : 0;
    }

    /* Sound level that is `distance` pixels from the orb now. */
    soundAt(distance, span) {
      const place = (LOOKS[this.state].way > 0 ? distance : span - distance) / FLOW / MOMENT;
      const first = Math.max(0, Math.min(Math.floor(place), PAST - 2)), part = place - first;
      return this.past[first] * (1 - part) + this.past[first + 1] * part;
    }

    height(distance, length) {
      const near = Math.min(1, distance / 26);
      const edge = Math.max(0, 1 - Math.max(0, distance - length * .55) / (length * .45));
      const shape = near * near * (3 - 2 * near) * edge * edge * (3 - 2 * edge);
      if (!shape) return 0;
      const { rest, loud, swell } = this.look;
      const strength = still.matches ? .5 * distance / length : this.soundAt(distance, length) ** .7;
      const ripple = .74 * Math.sin(distance / 6.6 + this.clock * 21) + .26 * Math.sin(distance / 3.9 + this.clock * 29);
      const wave = .76 * Math.sin(distance / 25 - this.clock * 7.5) + .24 * Math.sin(distance / 14 - this.clock * 11);
      return shape * (ripple * (1 - swell) + wave * swell) * (rest + loud * strength * Math.min(TALLEST, this.tall / 2 - 6));
    }

    paint() {
      const { pen, wide, tall, radius, state } = this;
      if (!wide) return;
      const style = getComputedStyle(document.documentElement);
      const colour = name => rgb(style.getPropertyValue(name).trim());
      const tint = state === 'error' ? colour('--red') : mix(colour('--cool'), colour('--warm'), this.look.warm);
      const core = light.matches ? tint : mix(tint, [255, 255, 255], .62);
      pen.clearRect(0, 0, wide, tall);
      pen.lineJoin = pen.lineCap = 'round';
      const length = (wide / 2 - radius - this.inset) * this.reach;
      if (length > 2) {
        for (const side of [1, -1]) {
          pen.save();
          pen.translate(wide / 2 + side * radius * .98, tall / 2);
          pen.scale(side, 1);
          this.side(length, tint, core);
          pen.restore();
        }
      }
      pen.save();
      pen.translate(wide / 2, tall / 2);
      if (state === 'off') this.ring(colour('--dim'));
      else this.orb(tint);
      pen.restore();
    }

    side(length, tint, core) {
      const { pen, state } = this;
      const fade = (colour, strength) => {
        const gradient = pen.createLinearGradient(0, 0, length, 0);
        gradient.addColorStop(0, ink(colour, strength));
        gradient.addColorStop(.5, ink(colour, strength * .8));
        gradient.addColorStop(1, ink(colour, 0));
        return gradient;
      };
      pen.beginPath();
      if (state === 'error') {         // the line is broken
        const gap = length / 5;
        pen.moveTo(0, 0); pen.lineTo(gap, 0);
        pen.moveTo(gap + 14, 6); pen.lineTo(length, 6);
      } else {
        const gap = this.look.swell > .9 ? 12 : 5;
        pen.moveTo(0, 0);
        for (let at = gap; at < length; at += gap) {
          const next = Math.min(length, at + gap);
          pen.quadraticCurveTo(at, -this.height(at, length), (at + next) / 2,
                               -(this.height(at, length) + this.height(next, length)) / 2);
        }
      }
      const strength = ['listening', 'speaking'].includes(state) ? 1 : .6;
      for (const [width, glow] of [[13, .02], [9, .035], [6, .06], [3.5, .1]]) {  // steps too small to see an edge
        pen.strokeStyle = fade(tint, glow * strength);
        pen.lineWidth = width;
        pen.stroke();
      }
      pen.strokeStyle = fade(core, .95 * strength + .05);
      pen.lineWidth = 2;
      pen.stroke();
      if (['thinking', 'acting'].includes(state)) this.spot(length, tint, core);
    }

    /* The bead: there and back while thinking, always outwards while acting, two strokes while paused. */
    spot(length, tint, core) {
      const { pen, bead } = this, acting = this.state === 'acting';
      const along = acting ? bead : .5 - .5 * Math.cos(2 * Math.PI * bead), x = 6 + (length * .8 - 6) * along;
      if (this.held) {
        pen.strokeStyle = ink(core, 1);
        pen.lineWidth = 2.6;
        for (const side of [-3.5, 3.5]) {
          pen.beginPath(); pen.moveTo(x + side, -5); pen.lineTo(x + side, 5); pen.stroke();
        }
        return;
      }
      const shine = acting ? Math.min(1, 4 * bead, 4 * (1 - bead)) : 1;
      const halo = pen.createRadialGradient(x, 0, 0, x, 0, 13);
      halo.addColorStop(0, ink(tint, .55 * shine));
      halo.addColorStop(1, ink(tint, 0));
      pen.fillStyle = halo;
      pen.beginPath(); pen.arc(x, 0, 13, 0, 7); pen.fill();
      pen.fillStyle = ink(core, shine);
      pen.beginPath(); pen.arc(x, 0, 3.4, 0, 7); pen.fill();
    }

    /* No connection: an empty ring. */
    ring(colour) {
      const { pen, radius } = this;
      pen.strokeStyle = ink(colour, 1);
      pen.lineWidth = 1.8;
      pen.lineCap = 'butt';
      pen.setLineDash([5, 5]);
      pen.beginPath(); pen.arc(0, 0, radius, 0, 7); pen.stroke();
      pen.setLineDash([]);
    }

    orb(tint) {
      const { pen, radius, look, state } = this;
      const glow = Math.min(1, look.glow * .75 + this.sound * .4), outer = radius * 1.35;
      const halo = pen.createRadialGradient(0, 0, radius * .9, 0, 0, outer);
      halo.addColorStop(0, ink(tint, .6 * glow));
      halo.addColorStop(.5, ink(tint, .16 * glow));
      halo.addColorStop(1, ink(tint, 0));
      pen.fillStyle = halo;
      pen.beginPath(); pen.arc(0, 0, outer, 0, 7); pen.fill();
      const body = pen.createLinearGradient(0, -radius, 0, radius);
      body.addColorStop(0, '#141929');
      body.addColorStop(.55, '#0a0d1a');
      body.addColorStop(1, '#2b3557');
      pen.fillStyle = body;
      pen.beginPath(); pen.arc(0, 0, radius, 0, 7); pen.fill();
      if (state === 'error') {
        pen.strokeStyle = ink(mix(tint, [255, 255, 255], .3), 1);
        pen.lineWidth = 2.6;
        pen.beginPath();
        pen.moveTo(-radius * .62, -radius * .14); pen.lineTo(-radius * .12, -radius * .14);
        pen.moveTo(radius * .12, radius * .14); pen.lineTo(radius * .62, radius * .14);
        pen.stroke();
      } else if (look.water > .01) {
        pen.globalAlpha = look.water;
        this.horizon(mix(COOL, WARM, look.warm));
        pen.globalAlpha = 1;
      }
      const rim = pen.createLinearGradient(0, -radius, 0, radius);
      rim.addColorStop(0, 'rgba(255,255,255,.35)');
      rim.addColorStop(.45, 'rgba(255,255,255,.07)');
      rim.addColorStop(1, 'rgba(255,255,255,.24)');
      pen.strokeStyle = rim;
      pen.lineWidth = 1;
      pen.beginPath(); pen.arc(0, 0, radius * .985, 0, 7); pen.stroke();
    }

    /* Lit water in the glass. */
    horizon(tint) {
      const { pen, look } = this, inner = this.radius * .95, high = look.high + look.react * this.sound;
      const surface = () => {
        for (let at = 0; at <= 28; at++) {
          const x = -1 + at / 14;
          const wave = .72 * Math.sin(Math.PI * look.waves * x - this.travel)
                     + .28 * Math.sin(Math.PI * look.waves * 1.7 * x + 2 * this.travel);
          pen.lineTo(x * inner, -wave * high * inner * (1 - x * x) ** 1.4);
        }
      };
      const water = pen.createLinearGradient(0, -high * inner, 0, inner);
      water.addColorStop(0, ink(tint, .78));
      water.addColorStop(.35, ink(tint, .3));
      water.addColorStop(1, ink(tint, .12));
      pen.fillStyle = water;
      pen.beginPath();
      surface();
      pen.arc(0, 0, inner, 0, Math.PI);
      pen.fill();
      pen.strokeStyle = ink(mix(tint, [255, 255, 255], .75), 1);
      pen.lineWidth = Math.max(1.4, this.radius * .06);
      pen.beginPath();
      surface();
      pen.stroke();
    }
  };
})();
