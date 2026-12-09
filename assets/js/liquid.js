/* ==========================================================================
   Liquid crimson light
   A tiny WebGL shader that paints slow, scroll-reactive liquid light behind
   the page. Progressive enhancement: if WebGL is unavailable, or the visitor
   prefers reduced motion, the CSS aurora in style.css is used instead.
   ========================================================================== */
(function () {
  'use strict';

  var canvas = document.getElementById('liquid');
  var root = document.documentElement;
  if (!canvas) return;

  var reduceQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  if (reduceQuery.matches) return;

  var gl = canvas.getContext('webgl', {
    alpha: true,
    antialias: false,
    depth: false,
    stencil: false,
    premultipliedAlpha: false,
    powerPreference: 'low-power'
  });
  if (!gl) return;

  var VERTEX = [
    'attribute vec2 a_pos;',
    'void main() {',
    '  gl_Position = vec4(a_pos, 0.0, 1.0);',
    '}'
  ].join('\n');

  var FRAGMENT = [
    'precision mediump float;',
    'uniform vec2 u_res;',
    'uniform float u_time;',
    'uniform float u_scroll;',
    'uniform float u_vel;',
    'uniform vec2 u_pointer;',
    '',
    'float hash(vec2 p) {',
    '  p = fract(p * vec2(123.34, 456.21));',
    '  p += dot(p, p + 45.32);',
    '  return fract(p.x * p.y);',
    '}',
    '',
    'float noise(vec2 p) {',
    '  vec2 i = floor(p);',
    '  vec2 f = fract(p);',
    '  vec2 u = f * f * (3.0 - 2.0 * f);',
    '  return mix(',
    '    mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),',
    '    mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x),',
    '    u.y',
    '  );',
    '}',
    '',
    'float fbm(vec2 p) {',
    '  float v = 0.0;',
    '  float a = 0.55;',
    '  for (int i = 0; i < 3; i++) {',
    '    v += a * noise(p);',
    '    p = p * 2.03 + vec2(13.7, 7.1);',
    '    a *= 0.5;',
    '  }',
    '  return v;',
    '}',
    '',
    'void main() {',
    '  vec2 uv = gl_FragCoord.xy / u_res;',
    '  vec2 p = uv - 0.5;',
    '  p.x *= u_res.x / u_res.y;',
    '',
    '  float t = u_time * 0.11 + u_scroll * 0.30;',
    '  float drift = u_scroll * 0.55;',
    '',
    '  vec2 q = vec2(',
    '    fbm(p * 1.6 + vec2(0.0, -t * 1.8)),',
    '    fbm(p * 1.6 + vec2(5.1, t * 1.4))',
    '  );',
    '  vec2 r = vec2(',
    '    fbm(p * 2.2 + q * 1.5 + vec2(1.8, 8.4) + t),',
    '    fbm(p * 2.2 + q * 1.5 + vec2(9.1, 2.2) - t * 0.8)',
    '  );',
    '  float f = fbm(p * 3.3 + r * 1.5 + vec2(0.0, drift * 1.4));',
    '',
    '  // Liquid masses, thin caustic contours and their soft halo.',
    '  float body = smoothstep(0.42, 0.60, f);',
    '  float line = 1.0 - smoothstep(0.0, 0.028, abs(f - 0.5));',
    '  float halo = 1.0 - smoothstep(0.0, 0.13, abs(f - 0.5));',
    '  float swell = 0.5 + 0.5 * sin(p.y * 2.6 - t * 2.2 + f * 3.0);',
    '  body *= 0.6 + 0.4 * swell;',
    '',
    '  vec2 pointer = vec2(u_pointer.x, 1.0 - u_pointer.y);',
    '  vec2 dp = (uv - pointer) * vec2(u_res.x / u_res.y, 1.0);',
    '  float pool = exp(-dot(dp, dp) * 5.5);',
    '',
    '  float heat = clamp(u_scroll * 1.2 + abs(u_vel) * 0.8, 0.0, 1.0);',
    '',
    '  vec3 deep = vec3(0.42, 0.01, 0.05);',
    '  vec3 hot = vec3(1.0, 0.14, 0.20);',
    '  vec3 whitehot = vec3(1.0, 0.55, 0.42);',
    '  vec3 tint = mix(hot, vec3(1.0, 0.44, 0.20), smoothstep(0.55, 1.0, heat) * 0.7);',
    '',
    '  vec3 col = mix(deep, tint, clamp(body * 0.9 + halo * 0.6 + pool * 0.5, 0.0, 1.0));',
    '  col = mix(col, whitehot, line * 0.35);',
    '',
    '  float a = body * 0.34 + halo * 0.22 + line * 0.50 + pool * 0.16 + abs(u_vel) * line * 0.2;',
    '  float calm = smoothstep(0.05, 0.65, abs(uv.y - 0.5));',
    '  a *= 0.72 + 0.28 * calm;',
    '  a = clamp(a, 0.0, 0.50);',
    '',
    '  gl_FragColor = vec4(col, a);',
    '}'
  ].join('\n');

  function compile(type, source) {
    var shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      gl.deleteShader(shader);
      return null;
    }
    return shader;
  }

  var vertexShader = compile(gl.VERTEX_SHADER, VERTEX);
  var fragmentShader = compile(gl.FRAGMENT_SHADER, FRAGMENT);
  if (!vertexShader || !fragmentShader) return;

  var program = gl.createProgram();
  gl.attachShader(program, vertexShader);
  gl.attachShader(program, fragmentShader);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
  gl.useProgram(program);

  var buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(
    gl.ARRAY_BUFFER,
    new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
    gl.STATIC_DRAW
  );
  var position = gl.getAttribLocation(program, 'a_pos');
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);

  var uRes = gl.getUniformLocation(program, 'u_res');
  var uTime = gl.getUniformLocation(program, 'u_time');
  var uScroll = gl.getUniformLocation(program, 'u_scroll');
  var uVel = gl.getUniformLocation(program, 'u_vel');
  var uPointer = gl.getUniformLocation(program, 'u_pointer');

  var finePointer = window.matchMedia('(pointer: fine)').matches;
  var bufferScale = finePointer ? 0.58 : 0.42;

  var scrollSmooth = 0;
  var velocity = 0;
  var lastScroll = window.scrollY || window.pageYOffset || 0;
  var pointerX = 0.5;
  var pointerY = 0.38;
  var pointerTargetX = pointerX;
  var pointerTargetY = pointerY;

  function resize() {
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    var scale = dpr * bufferScale;
    var width = Math.max(1, Math.round(window.innerWidth * scale));
    var height = Math.max(1, Math.round(window.innerHeight * scale));
    if (canvas.width === width && canvas.height === height) return;
    canvas.width = width;
    canvas.height = height;
    gl.viewport(0, 0, width, height);
    gl.uniform2f(uRes, width, height);
  }

  function onPointerMove(event) {
    pointerTargetX = event.clientX / Math.max(1, window.innerWidth);
    pointerTargetY = event.clientY / Math.max(1, window.innerHeight);
  }

  var running = false;
  var rafId = 0;
  var previous = 0;

  function frame(now) {
    rafId = window.requestAnimationFrame(frame);

    var elapsed = now - previous;
    if (elapsed < 1000 / 32) return;
    var dt = Math.min(0.09, elapsed / 1000);
    previous = now;

    var y = window.scrollY || window.pageYOffset || 0;
    var range = root.scrollHeight - window.innerHeight;
    var target = range > 0 ? Math.min(1, Math.max(0, y / range)) : 0;
    scrollSmooth += (target - scrollSmooth) * 0.12;

    var instant = (y - lastScroll) / Math.max(1, dt * 1000) * 0.9;
    lastScroll = y;
    instant = Math.max(-1, Math.min(1, instant));
    velocity += (instant - velocity) * 0.18;
    velocity *= 0.94;

    pointerX += (pointerTargetX - pointerX) * 0.06;
    pointerY += (pointerTargetY - pointerY) * 0.06;

    gl.uniform1f(uTime, now / 1000);
    gl.uniform1f(uScroll, scrollSmooth);
    gl.uniform1f(uVel, velocity);
    gl.uniform2f(uPointer, pointerX, pointerY);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
  }

  function start() {
    if (running || reduceQuery.matches) return;
    running = true;
    previous = 0;
    rafId = window.requestAnimationFrame(frame);
  }

  function stop() {
    running = false;
    window.cancelAnimationFrame(rafId);
  }

  resize();
  gl.clearColor(0, 0, 0, 0);
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
  root.classList.add('liquid-on');
  start();

  window.addEventListener('resize', resize, { passive: true });
  if (finePointer) {
    window.addEventListener('pointermove', onPointerMove, { passive: true });
  }

  document.addEventListener('visibilitychange', function () {
    if (document.hidden) {
      stop();
    } else {
      start();
    }
  });

  function onMotionChange() {
    if (reduceQuery.matches) {
      stop();
      root.classList.remove('liquid-on');
    } else {
      root.classList.add('liquid-on');
      start();
    }
  }
  if (reduceQuery.addEventListener) {
    reduceQuery.addEventListener('change', onMotionChange);
  }

  canvas.addEventListener('webglcontextlost', function (event) {
    event.preventDefault();
    stop();
    root.classList.remove('liquid-on');
  });
})();
