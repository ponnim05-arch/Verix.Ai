import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import App from './App'

it('switches between the upload page and the settings page', () => {
  render(<App />)
  expect(screen.getByText(/verify a document/i)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Settings' }))
  expect(screen.getByLabelText(/vision provider/i)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Verify' }))
  expect(screen.getByText(/verify a document/i)).toBeInTheDocument()
})
