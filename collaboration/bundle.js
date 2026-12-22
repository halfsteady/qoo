// Write a portable offline copy to stdout. No package manager required.
const fs = require('node:fs');
const path = require('node:path');
const read = file => fs.readFileSync(path.join(__dirname, file), 'utf8');
const html = read('index.html')
  .replace('<link rel="stylesheet" href="style.css">', () => '<style>\n' + read('style.css') + '</style>')
  .replace(/<script src="(model|demo)\.js"><\/script>/g,
    (_, name) => '<script>\n' + read(name + '.js') + '</script>');
process.stdout.write(html);
