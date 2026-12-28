'use strict';

const fs = require('node:fs');

/**
 * A imagem oficial ja fornece o servidor LibreChat. Esta alteracao pequena monta
 * a ponte do complemento antes de qualquer parser que possa consumir o upload.
 * Nao substitui o ficheiro inteiro, nao altera rotas existentes e falha o build
 * se o ponto de integracao esperado mudar numa imagem futura.
 */
function patchSource(source) {
  const marker = '// IA_BOX_COMPANY_DATA_NATIVE';
  if (source.includes(marker)) {
    if (!source.includes("app.use('/api/company-data', require('./company-data-proxy.cjs')());")) {
      throw new Error('A marcacao da ponte existe, mas a montagem nao corresponde.');
    }
    return source; // Uma segunda execucao nao deve duplicar a rota.
  }
  const anchors = [
    /^([ \t]*)app\.use\(excludeRumBodyParser\(express\.json\(/m,
    /^([ \t]*)app\.use\(express\.json\(/m,
  ];
  const anchor = anchors.map((pattern) => source.match(pattern)).find(Boolean);
  if (!anchor) {
    throw new Error('Nao foi encontrado o parser JSON esperado do LibreChat v0.8.9.');
  }
  const indent = anchor[1];
  const insertion = indent + marker + '\n' +
    indent + "app.use('/api/company-data', require('./company-data-proxy.cjs')());\n";
  return source.slice(0, anchor.index) + insertion + source.slice(anchor.index);
}

if (require.main === module) {
  const path = process.argv[2];
  if (!path) throw new Error('Indique o caminho de api/server/index.js.');
  const original = fs.readFileSync(path, 'utf8');
  fs.writeFileSync(path, patchSource(original), 'utf8');
  console.log('Ponte Documentos da empresa montada antes do parser JSON.');
}
module.exports = { patchSource };
