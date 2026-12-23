/** "850 MB", then "3.4 GB". */
export const megabytes = (size: number) => size < 1000 ? `${Math.round(size)} MB` : `${(size / 1024).toLocaleString(undefined, { maximumFractionDigits: 1 })} GB`
export const bytes = (size: number) => megabytes(size / 1024 ** 2)
