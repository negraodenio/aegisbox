import React from 'react';
import ReactDOM from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import ControlCenter from '../../source-patches/client/src/components/ControlCenter';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <MemoryRouter initialEntries={['/control-center']}>
      <ControlCenter />
    </MemoryRouter>
  </React.StrictMode>,
);
